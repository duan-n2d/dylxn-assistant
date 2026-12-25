"""
Parsers for YAML and CSV knowledge files: schemas, contracts, glossaries, mappings.

Both keep the original text as evidence instead of re-serialising it, and both
repeat the context (parent key, column names) in every section, because only the
content of a chunk is embedded.
"""

import csv
import io
from pathlib import Path

import yaml

from de_assistant.ingestion.chunker import DEFAULT_MAX_CHARS
from de_assistant.ingestion.models import Document
from de_assistant.ingestion.parser import read_text

# Target size when rows or lines are grouped. E5 reads at most 512 tokens, and
# YAML and tables use more tokens per character than prose.
GROUP_CHARS = 1000

# A shorter run of top-level scalars (`version: 2`) is a preamble, not a section.
PREAMBLE_CHARS = 200

NAME_KEYS = ("name", "id", "title", "key", "term")

Section = tuple[str | None, int, int]  # heading, first line, last line (exclusive)


# --- YAML --------------------------------------------------------------------


def _short(text: str) -> str:
    return " ".join(text.split())[:80]


def _label(node: yaml.Node, fallback: str) -> str:
    """
    Name of a mapping such as `- name: fct_orders`, or the fallback.
    """
    if isinstance(node, yaml.MappingNode):
        names = {
            key.value: value.value
            for key, value in node.value
            if isinstance(key, yaml.ScalarNode) and isinstance(value, yaml.ScalarNode)
        }
        for name_key in NAME_KEYS:
            if names.get(name_key):
                return _short(names[name_key])
    return fallback


def _start_line(lines: list[str], node: yaml.Node) -> int:
    """
    First line of an entry, including the comments directly above it.
    """

    def indent(line: str) -> int:
        return len(line) - len(line.lstrip())

    line = node.start_mark.line
    limit = indent(lines[line])  # a deeper comment belongs to the entry above
    while line > 0:
        above = lines[line - 1]
        is_comment = above.lstrip().startswith("#") and indent(above) <= limit
        if not is_comment and above.strip() != "-":
            break
        line -= 1
    return line


def _entries(root: yaml.Node) -> list[tuple[yaml.Node, str, bool]]:
    """
    (first node, heading, is scalar) for each part a large document is split into.

    One part per top-level entry, or per item when the entry is a list of mappings.
    """
    if isinstance(root, yaml.SequenceNode):
        return [
            (item, _label(item, f"[{n}]"), isinstance(item, yaml.ScalarNode))
            for n, item in enumerate(root.value, start=1)
        ]

    entries = []
    for key, value in root.value:
        name = _short(key.value) if isinstance(key, yaml.ScalarNode) else "?"
        # An inline list has no lines of its own, and an alias sits where its anchor is.
        is_block_list = (
            isinstance(value, yaml.SequenceNode)
            and not value.flow_style
            and value.start_mark.line >= key.start_mark.line
        )
        items = value.value if is_block_list else []
        if items and all(isinstance(item, yaml.MappingNode) for item in items):
            for n, item in enumerate(items, start=1):
                # The first item starts at its parent key, so that line is not lost.
                entries.append(
                    (key if n == 1 else item, f"{name} › {_label(item, f'[{n}]')}", False)
                )
        else:
            entries.append((key, name, isinstance(value, yaml.ScalarNode)))
    return entries


def _split_document(root: yaml.Node, lines: list[str], start: int, end: int) -> list[Section]:
    """
    Split lines[start:end] into sections.

    Every line belongs to exactly one section. If two entries share a line, or an
    aliased item points back to its anchor, the document stays whole.
    """
    if not isinstance(root, yaml.CollectionNode) or not root.value:
        return [(None, start, end)]

    entries = _entries(root)
    starts = [_start_line(lines, node) for node, _, _ in entries]
    if starts[0] < start or starts[-1] >= end or starts != sorted(set(starts)):
        return [(None, start, end)]
    starts[0] = start

    sections: list[Section] = []
    for (_, heading, scalar), first, last in zip(entries, starts, [*starts[1:], end], strict=True):
        follows_scalars = bool(sections) and sections[-1][0] is None
        if scalar:
            if follows_scalars:
                first = sections.pop()[1]
            sections.append((None, first, last))
        else:
            if follows_scalars and len("".join(lines[sections[-1][1] : first])) < PREAMBLE_CHARS:
                first = sections.pop()[1]
            sections.append((heading, first, last))
    return sections


def _clean(lines: list[str]) -> list[str]:
    """
    Drop blank lines and document markers at both ends.
    """
    start, end = 0, len(lines)
    while start < end and lines[start].strip() in ("", "---", "..."):
        start += 1
    while end > start and lines[end - 1].strip() in ("", "---", "..."):
        end -= 1
    return lines[start:end]


def _group(parts: list[str], max_chars: int) -> list[list[str]]:
    """
    Group consecutive parts up to max_chars; a longer part is a group of its own.
    """
    groups: list[list[str]] = []
    size = 0
    for part in parts:
        if not groups or size + len(part) > max_chars:
            groups.append([])
            size = 0
        groups[-1].append(part)
        size += len(part)
    return groups


def parse_yaml(path: Path, source: str | None = None) -> list[Document]:
    """
    Parse a YAML file into sections of its original text, comments included.

    The YAML is only composed, never constructed: custom tags are accepted, no
    object is created and aliases are not expanded.
    """
    # Same line breaks as PyYAML counts; it rejects the other ones splitlines knows.
    lines = read_text(path).splitlines(keepends=True)
    roots = [
        root
        for root in yaml.compose_all("".join(lines), Loader=yaml.SafeLoader)
        if not (isinstance(root, yaml.ScalarNode) and root.value == "")
    ]
    starts = [0, *(_start_line(lines, root) for root in roots[1:]), len(lines)]

    documents = []
    for n, root in enumerate(roots, start=1):
        start, end = starts[n - 1], starts[n]
        prefix = _label(root, f"document {n}") if len(roots) > 1 else None

        sections = [(None, start, end)]
        if len("".join(_clean(lines[start:end]))) > DEFAULT_MAX_CHARS:
            sections = _split_document(root, lines, start, end)

        for name, first, last in sections:
            heading = " › ".join(part for part in (prefix, name) if part) or None
            section = _clean(lines[first:last])
            context = f"{heading}\n" if heading and name else ""
            parts = [section]
            if len(context) + len("".join(section)) > DEFAULT_MAX_CHARS:
                # Cut between lines; each part repeats the heading.
                context = f"{heading}\n" if heading else ""
                parts = _group(section, GROUP_CHARS)
            for part in parts:
                content = "".join(part).strip("\n").rstrip()
                if not content:
                    continue
                documents.append(
                    Document(
                        source=source or path.as_posix(),
                        title=path.name,
                        heading=heading,
                        content=context + content,
                    )
                )
    return documents


# --- CSV ---------------------------------------------------------------------


def _detect_delimiter(text: str) -> str:
    """
    The delimiter that gives the header the most columns; a comma when tied.
    """

    def columns(delimiter: str) -> int:
        rows = csv.reader(io.StringIO(text), delimiter=delimiter)
        return len(next((row for row in rows if row), []))

    return max(",;\t|", key=columns)


def parse_csv(path: Path, source: str | None = None) -> list[Document]:
    """
    Parse a CSV file with a header row into groups of `column: value` rows.

    A row with a different number of cells than the header rejects the file: its
    values would be shown under the wrong column. Rows are numbered as in a
    spreadsheet, with the header as row 1.
    """
    text = read_text(path)
    header: list[str] | None = None
    rows: list[tuple[int, str]] = []

    reader = csv.reader(io.StringIO(text), delimiter=_detect_delimiter(text), strict=True)
    for number, cells in enumerate(reader, start=1):
        if not any(cell.strip() for cell in cells):
            continue
        if header is None:
            header = [cell.strip() or f"column_{n}" for n, cell in enumerate(cells, start=1)]
            continue
        if len(cells) != len(header):
            raise ValueError(f"row {number} has {len(cells)} cells, the header has {len(header)}")
        values = zip(header, (cell.strip() for cell in cells), strict=True)
        rows.append((number, "\n".join(f"{name}: {value}" for name, value in values if value)))

    documents = []
    start = 0
    for group in _group([row for _, row in rows], GROUP_CHARS):
        first, last = rows[start][0], rows[start + len(group) - 1][0]
        start += len(group)
        documents.append(
            Document(
                source=source or path.as_posix(),
                title=path.name,
                heading=f"row {first}" if first == last else f"rows {first}-{last}",
                content="\n\n".join(group),
            )
        )
    return documents
