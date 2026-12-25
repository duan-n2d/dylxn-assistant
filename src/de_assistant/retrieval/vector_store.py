import hashlib
import uuid
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointIdsList, PointStruct, VectorParams

from de_assistant.ingestion.chunker import Chunk

DEFAULT_COLLECTION = "knowledge"
DEFAULT_VECTOR_SIZE = 384
DEFAULT_STORAGE_PATH = Path("data/qdrant")


def make_point_id(chunk_id: str) -> str:
    """
    Generate a deterministic UUID for a chunk.
    """
    digest = hashlib.sha256(chunk_id.encode("utf-8")).hexdigest()

    return str(uuid.UUID(digest[:32]))


def get_client(
    storage_path: Path = DEFAULT_STORAGE_PATH,
) -> QdrantClient:
    """
    Create a persistent local Qdrant client.
    """
    storage_path.mkdir(
        parents=True,
        exist_ok=True,
    )

    return QdrantClient(
        path=str(storage_path),
    )


def create_collection(
    client: QdrantClient,
    collection_name: str = DEFAULT_COLLECTION,
    vector_size: int = DEFAULT_VECTOR_SIZE,
    embedding_model: str | None = None,
) -> None:
    """
    Create the collection if it does not already exist.

    `embedding_model` is stored with the collection: vectors from two models can
    have the same size and still not be comparable.
    """
    if client.collection_exists(collection_name):
        return

    client.create_collection(
        collection_name=collection_name,
        vectors_config=VectorParams(
            size=vector_size,
            distance=Distance.COSINE,
        ),
        metadata={"embedding_model": embedding_model} if embedding_model else None,
    )


def get_embedding_model_name(
    client: QdrantClient,
    collection_name: str = DEFAULT_COLLECTION,
) -> str | None:
    """
    Model the stored vectors came from; None for no collection or an older index.
    """
    if not client.collection_exists(collection_name):
        return None

    return (client.get_collection(collection_name).config.metadata or {}).get("embedding_model")


def read_payloads(
    client: QdrantClient,
    collection_name: str = DEFAULT_COLLECTION,
) -> dict[str, dict[str, Any]]:
    """
    Return every stored payload by point id.
    """
    if not client.collection_exists(collection_name):
        return {}

    payloads: dict[str, dict[str, Any]] = {}
    offset = None

    while True:
        points, offset = client.scroll(collection_name, limit=1000, offset=offset)
        payloads.update({str(point.id): point.payload or {} for point in points})
        if offset is None:
            return payloads


def delete_points(
    client: QdrantClient,
    point_ids: list[str],
    collection_name: str = DEFAULT_COLLECTION,
) -> None:
    if point_ids:
        client.delete(collection_name, points_selector=PointIdsList(points=point_ids))


def drop_collection(
    client: QdrantClient,
    collection_name: str = DEFAULT_COLLECTION,
) -> None:
    """
    Delete the collection and make sure its points are gone.

    On Windows the embedded client can fail to remove the storage file, because it
    is still open, and reports no error. A new collection with the same name would
    then load the old points, so they are deleted first.
    """
    delete_points(client, list(read_payloads(client, collection_name)), collection_name)
    client.delete_collection(collection_name)


def chunk_payload(chunk: Chunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.id,
        "source": chunk.source,
        "title": chunk.title,
        "heading": chunk.heading,
        "content": chunk.content,
        "metadata": chunk.metadata,
    }


def upsert_chunks(
    client: QdrantClient,
    chunks: list[Chunk],
    embeddings: list[list[float]],
    collection_name: str = DEFAULT_COLLECTION,
) -> None:
    """
    Store chunk vectors and retrieval metadata in Qdrant.
    """
    upsert_payloads(
        client,
        [chunk_payload(chunk) for chunk in chunks],
        embeddings,
        collection_name,
    )


def upsert_payloads(
    client: QdrantClient,
    payloads: list[dict[str, Any]],
    embeddings: list[list[float]],
    collection_name: str = DEFAULT_COLLECTION,
) -> None:
    if len(payloads) != len(embeddings):
        raise ValueError("Number of chunks must match number of embeddings.")

    points = [
        PointStruct(
            id=make_point_id(payload["chunk_id"]),
            vector=embedding,
            payload=payload,
        )
        for payload, embedding in zip(payloads, embeddings, strict=True)
    ]

    client.upsert(
        collection_name=collection_name,
        points=points,
    )


def search(
    client: QdrantClient,
    query_vector: list[float],
    limit: int = 5,
    collection_name: str = DEFAULT_COLLECTION,
):
    """
    Search the knowledge index.
    """
    return client.query_points(
        collection_name=collection_name,
        query=query_vector,
        limit=limit,
        with_payload=True,
    ).points
