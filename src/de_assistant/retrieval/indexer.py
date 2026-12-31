"""Bring the local Qdrant and SQLite indexes in line with the knowledge files."""

import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from de_assistant.ingestion.corpus import Corpus
from de_assistant.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL, embed_documents
from de_assistant.retrieval.keyword_store import (
    DEFAULT_FTS_DB,
    begin_sync,
    index_chunks,
    read_chunks,
)
from de_assistant.retrieval.vector_store import (
    DEFAULT_COLLECTION,
    chunk_payload,
    create_collection,
    delete_points,
    drop_collection,
    get_embedding_model_name,
    make_point_id,
    read_payloads,
    upsert_payloads,
)

# Vectors are saved after each batch, so an interrupted build continues from there.
EMBED_BATCH = 64


@dataclass
class SyncReport:
    added: int
    updated: int
    unchanged: int
    deleted: int
    retained: int  # chunks kept from the last good version of a file that fails to parse
    rebuilt: bool


def _canonical(payload: dict[str, Any] | None) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def _last_good_chunks(
    corpus: Corpus, payloads: Iterable[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """
    Stored chunks of the files that cannot be read now, by point id.

    An index built on Windows by an older version has backslashes in the source;
    those chunks are kept under the id the file has today.
    """
    kept = {}
    for payload in payloads:
        old = payload.get("source") or ""
        source = old if corpus.has_failed(old) else old.replace("\\", "/")
        if not payload.get("chunk_id") or not corpus.has_failed(source):
            continue
        if source != old:
            payload = {
                **payload,
                "source": source,
                "chunk_id": source + payload["chunk_id"][len(old) :],
                "metadata": {**(payload.get("metadata") or {}), "source": source},
            }
        kept[make_point_id(payload["chunk_id"])] = payload
    return kept


def sync_index(
    client: QdrantClient,
    corpus: Corpus,
    *,
    embed: Callable[[list[str]], list[list[float]]] = embed_documents,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    db_path: Path = DEFAULT_FTS_DB,
    rebuild: bool = False,
) -> SyncReport:
    """
    Embed new and changed chunks, delete the ones that are gone, keep the rest.

    What is already indexed is read from Qdrant itself, not from a separate state
    file that could disagree with it. The keyword index is small and is rewritten
    every time from the same chunks, so a run that stopped halfway is repaired by
    the next one.
    """
    if not corpus.chunks:
        raise ValueError("No chunks to index; the existing index was left unchanged.")

    rebuild = rebuild or get_embedding_model_name(client) != embedding_model
    stored = read_payloads(client)

    # Never merge interrupted Qdrant batches into a committed file. If this was
    # the file's first build, there may be no complete version to retain.
    # Legacy vector-only stores have no keyword database or sync marker.
    previous = read_chunks(db_path) if db_path.is_file() else stored.values()
    retained = _last_good_chunks(corpus, previous)
    wanted = {make_point_id(chunk.id): chunk_payload(chunk) for chunk in corpus.chunks} | retained

    changed = [
        point_id
        for point_id, payload in wanted.items()
        if point_id not in stored or _canonical(stored[point_id]) != _canonical(payload)
    ]
    # Texts of similar length share a batch, which keeps padding (wasted CPU) low.
    pending = sorted(wanted if rebuild else changed, key=lambda i: len(wanted[i]["content"]))

    if len(wanted) != len(corpus.chunks) + len(retained):
        raise ValueError("Duplicate chunk identity; refusing to overwrite evidence.")
    size = None
    for start in range(0, len(pending), EMBED_BATCH):
        batch = [wanted[point_id] for point_id in pending[start : start + EMBED_BATCH]]
        vectors = embed([payload["content"] for payload in batch])

        if len(vectors) != len(batch) or not vectors[0]:
            raise ValueError("Missing embeddings in batch.")
        size = size or len(vectors[0])
        if any(
            len(v) != size or not all(math.isfinite(x) for x in v) or not any(v) for v in vectors
        ):
            raise ValueError("Invalid embedding in batch.")
        if start == 0 and not rebuild and size != _vector_size(client):
            return sync_index(
                client,
                corpus,
                embed=embed,
                embedding_model=embedding_model,
                db_path=db_path,
                rebuild=True,
            )

        if start == 0:
            begin_sync(db_path)
            if rebuild:
                drop_collection(client)
                create_collection(client, vector_size=size, embedding_model=embedding_model)
        upsert_payloads(client, batch, vectors)

    stale = [point_id for point_id in stored if point_id not in wanted]
    if not rebuild and stale:
        if not pending:
            begin_sync(db_path)
        delete_points(client, stale)

    index_chunks(list(wanted.values()), db_path, complete_sync=True)

    added = sum(point_id not in stored for point_id in wanted)
    return SyncReport(
        added=added,
        updated=len(changed) - added,
        unchanged=len(wanted) - len(changed),
        deleted=len(stale),
        retained=len(retained),
        rebuilt=rebuild,
    )


def _vector_size(client: QdrantClient) -> int:
    return client.get_collection(DEFAULT_COLLECTION).config.params.vectors.size
