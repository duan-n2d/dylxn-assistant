import json
from pathlib import Path
from typing import Any

import yaml
from markdown_it import MarkdownIt

from de_assistant.ingestion.models import Document


def read_text(path: Path) -> str:
    """
    Read a knowledge file as UTF-8, with or without a byte order mark.

    Line endings become "\n", so a Windows and a Linux checkout of the same file
    give the same chunks.
    """
    raw = path.read_bytes()

    if b"\x00" in raw:
        raise ValueError("contains NUL bytes; save the file as UTF-8 text")

    return raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def _to_text(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _json_safe(metadata: dict[Any, Any]) -> dict[str, Any]:
    """
    Turn YAML dates into ISO strings; both indexes store metadata as JSON.
    """
    return json.loads(json.dumps(metadata, default=_to_text))


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """
    Parse YAML frontmatter from a Markdown document.

    The delimiters are whole `---` lines, so `title: A --- B` is not cut short. A
    block that is not a mapping is ordinary text between two horizontal rules,
    and it stays in the body.
    """
    lines = text.split("\n")

    if lines[0].rstrip() != "---":
        return {}, text

    end = next((i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)

    if end is None:
        return {}, text

    header = "\n".join(lines[1:end])
    if any(isinstance(token, yaml.tokens.AliasToken) for token in yaml.scan(header)):
        raise ValueError("Aliases are unsupported in Markdown frontmatter")
    metadata = yaml.safe_load(header)
    if metadata is None:  # nothing, or only comments
        metadata = {}

    if not isinstance(metadata, dict):
        return {}, text

    return _json_safe(metadata), "\n".join(lines[end + 1 :]).lstrip()


def parse_markdown(path: Path, source: str | None = None) -> list[Document]:
    """
    Parse a Markdown file into heading-aware Documents.

    `source` is the stable id of the file. The default is the path with forward
    slashes, so chunk ids do not depend on the OS.
    """
    source = source or path.as_posix()

    metadata, body = parse_frontmatter(read_text(path))

    md = MarkdownIt()
    tokens = md.parse(body)

    title = metadata.get("title")
    if title is not None:
        title = str(title)

    documents: list[Document] = []

    current_heading: str | None = None
    current_heading_level: int | None = None
    current_content: list[str] = []

    inside_heading = False
    heading_buffer: list[str] = []

    def flush_document() -> None:
        nonlocal current_content

        content = "\n".join(current_content).strip()

        if not content:
            current_content = []
            return

        document_metadata = {
            **metadata,
        }

        if current_heading_level is not None:
            document_metadata["heading_level"] = current_heading_level

        documents.append(
            Document(
                source=source,
                title=title or current_heading or path.stem,
                heading=current_heading,
                content=content,
                metadata=document_metadata,
            )
        )

        current_content = []

    for token in tokens:
        # ---------------------------------------------------------
        # Heading
        # ---------------------------------------------------------
        if token.type == "heading_open":
            flush_document()

            inside_heading = True
            heading_buffer = []

            current_heading_level = int(token.tag[1])

            continue

        if token.type == "heading_close":
            current_heading = " ".join(heading_buffer).strip()

            if title is None and current_heading_level == 1:
                title = current_heading

            inside_heading = False
            heading_buffer = []

            continue

        # ---------------------------------------------------------
        # Inline text
        # ---------------------------------------------------------
        if token.type == "inline":
            text_content = token.content.strip()

            if inside_heading:
                heading_buffer.append(text_content)
            elif text_content:
                current_content.append(text_content)

            continue

        # ---------------------------------------------------------
        # Fenced code block
        # ---------------------------------------------------------
        if token.type == "fence":
            code = token.content.rstrip()

            language = token.info.strip()

            if language:
                current_content.append(f"```{language}\n{code}\n```")
            else:
                current_content.append(f"```\n{code}\n```")

            continue

        # ---------------------------------------------------------
        # Indented code block
        # ---------------------------------------------------------
        if token.type == "code_block":
            current_content.append(f"```\n{token.content.rstrip()}\n```")

            continue

    # Flush final section
    flush_document()

    return documents
