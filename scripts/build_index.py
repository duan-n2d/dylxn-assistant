"""
Bring the local index in line with knowledge/.

    python scripts/build_index.py

Only new and changed chunks are embedded; chunks of deleted files are removed. A
file that cannot be parsed is listed, its last good version stays searchable, and
the exit code is 1.
"""

import sqlite3
import sys

from de_assistant.ingestion.corpus import load_corpus
from de_assistant.retrieval.indexer import sync_index
from de_assistant.retrieval.keyword_store import DEFAULT_FTS_DB
from de_assistant.retrieval.vector_store import get_client


def main(root: str = "knowledge") -> int:
    # File names can hold characters a redirected Windows console cannot print.
    sys.stdout.reconfigure(errors="backslashreplace")

    try:
        corpus = load_corpus(root)
    except OSError as exc:
        print(f"Cannot read the knowledge directory: {exc}")
        return 1

    print(f"Files indexed : {len(corpus.indexed)}")
    print(f"Chunks        : {len(corpus.chunks)}")
    for source in corpus.empty:
        print(f"Empty, skipped: {source}")
    for source, kept in corpus.duplicates.items():
        print(f"Duplicate     : {source} (same content as {kept})")
    for source, reason in corpus.failures.items():
        print(f"FAILED        : {source}: {reason}")

    if not corpus.chunks:
        print("No chunks to index; the existing index was left unchanged.")
        return 1

    # The embedded Qdrant allows one process at a time. Open it before the slow part.
    try:
        client = get_client()
    except RuntimeError as exc:
        print(f"{exc}\nStop the API or any script that uses the index, then run this again.")
        return 1

    try:
        report = sync_index(client, corpus)
    except sqlite3.DatabaseError as exc:
        # Subclasses, for example "database is locked", do not mean a damaged file.
        if type(exc) is not sqlite3.DatabaseError:
            raise
        print(f"{DEFAULT_FTS_DB} is damaged ({exc}). Delete the file and run this again.")
        return 1
    finally:
        client.close()

    if report.rebuilt:
        print("Full rebuild  : no index yet, or it was built with another embedding model")
    print(
        f"Added {report.added}, updated {report.updated}, deleted {report.deleted}, "
        f"unchanged {report.unchanged}"
    )
    if report.retained:
        print(f"Kept {report.retained} chunks from the last good version of the failed files")

    return 1 if corpus.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
