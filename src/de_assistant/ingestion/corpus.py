"""Read the knowledge directory into chunks, one file at a time."""

import hashlib
import json
import os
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
    failures: dict[str, str] = field(default_factory=dict)  # source -> reason


def _load_file(path: Path, source: str) -> list[Chunk]:
    size = path.stat().st_size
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
    kept: dict[tuple[str, str], str] = {}

    for path in find_knowledge_files(root, PARSERS):
        source = f"{root.name}/{path.relative_to(root).as_posix()}"

        try:
            chunks = _load_file(path, source)
            content_key = (path.suffix.lower(), hashlib.sha256(path.read_bytes()).hexdigest())
        except Exception as exc:  # any parser or file system error belongs to this file only
            corpus.failures[source] = f"{type(exc).__name__}: {' '.join(str(exc).split())}"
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
