"""Read the knowledge directory into chunks, one file at a time."""

import hashlib
import json
import os
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path

from de_assistant.ingestion.chunker import Chunk, chunk_documents
from de_assistant.ingestion.loader import find_knowledge_files
from de_assistant.ingestion.parser import parse_markdown
from de_assistant.ingestion.structured import parse_csv, parse_yaml

PARSERS = {
    ".md": parse_markdown,
    ".yaml": parse_yaml,
    ".yml": parse_yaml,
    ".csv": parse_csv,
}

# A larger file is an export, not a note. It is rejected, never cut short silently.
MAX_FILE_BYTES = 1_000_000


@dataclass
class Corpus:
    chunks: list[Chunk] = field(default_factory=list)
    indexed: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    duplicates: dict[str, str] = field(default_factory=dict)  # source -> source that was kept
    failures: dict[str, str] = field(default_factory=dict)  # source, or "folder/" -> reason

    def has_failed(self, source: str) -> bool:
        """
        True for a file that failed and for any file below an unreadable folder.
        """
        return source in self.failures or any(
            failed.endswith("/") and source.startswith(failed) for failed in self.failures
        )


def _reason(exc: Exception) -> str:
    return f"{type(exc).__name__}: {' '.join(str(exc).split())}"


def _load_file(path: Path, source: str) -> list[Chunk]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular file")
    size = info.st_size
    if size > MAX_FILE_BYTES:
        raise ValueError(f"file has {size:,} bytes, the limit is {MAX_FILE_BYTES:,}")

    chunks = chunk_documents(PARSERS[path.suffix.lower()](path, source))

    # YAML escapes can produce text that SQLite and Qdrant cannot store. Find out
    # here, where it costs one file, and not halfway through writing the index.
    json.dumps([asdict(chunk) for chunk in chunks], ensure_ascii=False).encode("utf-8")

    return chunks


def load_corpus(root: str | Path) -> Corpus:
    """
    Parse and chunk every knowledge file.

    A source id is the folder name plus the path below it, so it is the same for
    `knowledge`, an absolute path, Windows and Linux. One bad file is recorded in
    `failures` and does not stop the others. Byte-identical files are indexed
    once, because copies would fill the top results with the same text; the first
    path in sorted order is kept.
    """
    root = Path(os.path.abspath(root))  # not resolve(): a symlink keeps its own name
    corpus = Corpus()
    kept: dict[tuple[object, str], str] = {}  # (parser, content hash) -> source

    def folder_failed(exc: OSError) -> None:
        folder = Path(exc.filename).relative_to(root).as_posix()
        corpus.failures[f"{root.name}/{folder}/"] = _reason(exc)

    for path in find_knowledge_files(root, PARSERS, folder_failed):
        source = f"{root.name}/{path.relative_to(root).as_posix()}"

        try:
            chunks = _load_file(path, source)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            content_key = (PARSERS[path.suffix.lower()], digest)
        except Exception as exc:  # any parser or file system error belongs to this file only
            corpus.failures[source] = _reason(exc)
            continue

        if not chunks:
            corpus.empty.append(source)
        elif content_key in kept:
            corpus.duplicates[source] = kept[content_key]
        else:
            kept[content_key] = source
            corpus.indexed.append(source)
            corpus.chunks.extend(chunks)

    return corpus
