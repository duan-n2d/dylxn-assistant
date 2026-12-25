from collections.abc import Collection
from pathlib import Path


def load_markdown_files(root: str | Path) -> list[Path]:
    """
    Find all Markdown files under the knowledge directory.

    The Cloudflare index is built from this list, so it stays Markdown-only: a
    format added for the local index must not start uploading files by itself.
    """
    root = Path(root)

    if not root.exists():
        raise FileNotFoundError(f"Knowledge directory not found: {root}")

    return sorted(root.rglob("*.md"))


def find_knowledge_files(root: str | Path, suffixes: Collection[str]) -> list[Path]:
    """
    Find the files to index locally, in the same order on every OS.

    Hidden files and folders are skipped: editors keep settings there (for
    example `.obsidian/`), not knowledge.
    """
    root = Path(root)

    if not root.is_dir():
        raise FileNotFoundError(f"Knowledge directory not found: {root}")

    found = []
    for path in root.rglob("*"):
        parts = path.relative_to(root).parts
        if any(part.startswith(".") for part in parts):
            continue
        if path.suffix.lower() in suffixes and path.is_file():
            found.append((parts, path))

    return [path for _, path in sorted(found)]
