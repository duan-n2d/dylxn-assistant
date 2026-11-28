"""Load knowledge/ into Cloudflare: embeddings -> Vectorize, chunks -> D1 FTS5.

Needs in .env (or the environment): CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN,
CLOUDFLARE_D1_DATABASE_ID. The D1 migration and the Vectorize index must already exist
(see cloudflare/README.md). Safe to re-run: it replaces the D1 rows, upserts the vectors and
deletes vectors of chunks that no longer exist.
"""

import json
import sys

from de_assistant import cloudflare
from de_assistant.config import settings
from de_assistant.ingestion.chunker import chunk_documents
from de_assistant.ingestion.loader import load_markdown_files
from de_assistant.ingestion.parser import parse_markdown

EMBED_BATCH = 32
UPSERT_BATCH = 200


def main() -> int:
    files = load_markdown_files("knowledge")
    documents = [doc for path in files for doc in parse_markdown(path)]
    chunks = chunk_documents(documents)
    print(f"Markdown files: {len(files)}  Chunks: {len(chunks)}")
    if not chunks:
        print("No chunks; refusing to wipe the index.", file=sys.stderr)
        return 1

    old_ids = {row["chunk_id"] for row in cloudflare.d1_query("SELECT chunk_id FROM chunks_fts")}

    print(f"Embedding with {settings.cloudflare_embedding_model}...")
    vectors: list[list[float]] = []
    for start in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[start : start + EMBED_BATCH]
        vectors.extend(cloudflare.embed([c.content for c in batch]))
        print(f"  {len(vectors)}/{len(chunks)}")

    print("Upserting vectors...")
    items = [
        {
            "id": cloudflare.vector_id(chunk.id),
            "values": vector,
            "metadata": {"chunk_id": chunk.id},
        }
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    for start in range(0, len(items), UPSERT_BATCH):
        cloudflare.vectorize_upsert(items[start : start + UPSERT_BATCH])

    stale = old_ids - {c.id for c in chunks}
    cloudflare.vectorize_delete([cloudflare.vector_id(i) for i in sorted(stale)])
    print(f"Deleted {len(stale)} stale vectors")

    print("Writing D1 rows...")
    cloudflare.d1_query("DELETE FROM chunks_fts")
    for chunk in chunks:
        cloudflare.d1_query(
            "INSERT INTO chunks_fts (chunk_id, source, title, heading, content, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                chunk.id,
                chunk.source,
                chunk.title,
                chunk.heading or "",
                chunk.content,
                json.dumps(chunk.metadata, ensure_ascii=False),
            ],
        )

    print("Done. Vectorize applies upserts asynchronously; queries may lag a few seconds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
