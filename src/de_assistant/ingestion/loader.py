import os
from collections.abc import Callable, Collection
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

    return sorted(
        p
        for p in root.rglob("*.md")
        if not p.is_symlink() and p.is_file() and p.resolve().is_relative_to(root.resolve())
    )


def find_knowledge_files(
    root: str | Path,
    suffixes: Collection[str],
    on_error: Callable[[OSError], None],
) -> list[Path]:
    """
    Find the files to index locally, in the same order on every OS.

    Hidden files and folders are skipped: editors keep settings there (for
    example `.obsidian/`), not knowledge. `on_error` is told about every folder
    that cannot be listed, so its files are not mistaken for deleted ones.
    """
    root = Path(root)

    if not root.is_dir():
        raise FileNotFoundError(f"Knowledge directory not found: {root}")

    os.listdir(root)  # an unreadable root is an error, not an empty knowledge base

    found = []
    for folder, subfolders, names in os.walk(root, onerror=on_error):
        subfolders[:] = [
            name
            for name in subfolders
            if not name.startswith(".") and not (Path(folder) / name).is_junction()
        ]
        for name in names:
            path = Path(folder) / name
            if (
                not name.startswith(".")
                and path.suffix.lower() in suffixes
                and not path.is_symlink()
            ):
                found.append((path.relative_to(root).parts, path))

    return [path for _, path in sorted(found)]
