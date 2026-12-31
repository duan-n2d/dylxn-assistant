import json
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Literal

from de_assistant import cloudflare
from de_assistant.config import settings
from de_assistant.retrieval.embeddings import embed_query
from de_assistant.retrieval.keyword_store import (
    DEFAULT_FTS_DB,
    build_match_query,
    check_sync,
    get_connection,
    keyword_search,
)
from de_assistant.retrieval.vector_store import get_client, search

RetrievalMode = Literal["hybrid", "semantic", "keyword"]

# Standard RRF constant (Cormack et al., 2009). Larger k flattens the
# difference between rank 1 and rank 10.
RRF_K = 60


@dataclass
class RetrievedChunk:
    score: float
    content: str
    source: str
    title: str
    heading: str | None
    metadata: dict[str, Any]
    chunk_id: str | None = None
    semantic_score: float | None = None
    keyword_score: float | None = None


def _identity(item: dict[str, Any]) -> str:
    """
    Key that identifies the same chunk in both indexes.

    Both Qdrant payloads and FTS rows carry `chunk_id`; fall back to the content
    fields for indexes built before `chunk_id` was stored.
    """
    chunk_id = item.get("chunk_id")
    if chunk_id:
        return str(chunk_id)

    return "|".join(str(item.get(key) or "") for key in ("source", "title", "heading", "content"))


class Retriever:
    """
    Semantic (Qdrant), keyword (SQLite FTS5 BM25) or hybrid retrieval.

    Hybrid mode fuses the two ranked lists with weighted Reciprocal Rank
    Fusion: score = w_sem / (k + rank_sem) + w_kw / (k + rank_kw). RRF uses
    ranks only, so cosine similarity (0..1) and BM25 (unbounded) never have to
    be put on the same scale.

    `min_score` is a floor on cosine similarity for semantic candidates; it does
    not apply to keyword candidates or to the fused score.
    """

    def __init__(
        self,
        limit: int = 5,
        hybrid_weight: float = 1.0,
        keyword_weight: float = 1.0,
        min_score: float = 0.0,
        mode: RetrievalMode = "hybrid",
        candidate_multiplier: int = 4,
        rrf_k: int = RRF_K,
        backend: Literal["local", "cloudflare"] | None = None,
    ) -> None:
        if mode not in ("hybrid", "semantic", "keyword"):
            raise ValueError(f"Unknown retrieval mode: {mode}")

        self.limit = limit
        self.hybrid_weight = hybrid_weight
        self.keyword_weight = keyword_weight
        self.min_score = min_score
        self.mode = mode
        self.candidate_multiplier = candidate_multiplier
        self.rrf_k = rrf_k
        # "hybrid" app mode reads the Cloudflare indexes over REST; "local" uses this machine.
        self.backend = backend or ("cloudflare" if settings.app_mode == "hybrid" else "local")
        self.client = get_client() if self.backend == "local" else None

    @property
    def candidate_limit(self) -> int:
        return max(self.limit * self.candidate_multiplier, self.limit)

    def _cloudflare_semantic(self, query: str) -> list[dict[str, Any]]:
        vector = cloudflare.embed([query])[0]
        matches = cloudflare.vectorize_query(vector, self.candidate_limit)
        scores = {
            m["metadata"]["chunk_id"]: float(m["score"])
            for m in matches
            if (m.get("metadata") or {}).get("chunk_id")
        }
        if not scores:
            return []

        marks = ",".join("?" for _ in scores)
        rows = cloudflare.d1_query(
            "SELECT chunk_id, source, title, heading, content, metadata FROM chunks_fts "
            f"WHERE chunk_id IN ({marks})",
            list(scores),
        )
        candidates = []
        for row in rows:
            try:
                row["metadata"] = json.loads(row.get("metadata") or "{}")
            except json.JSONDecodeError:
                row["metadata"] = {}
            row["score"] = scores[row["chunk_id"]]
            candidates.append(row)

        return sorted(candidates, key=lambda c: c["score"], reverse=True)

    def _cloudflare_keyword(self, query: str) -> list[dict[str, Any]]:
        match = build_match_query(query)
        if match is None:
            return []

        rows = cloudflare.d1_query(
            "SELECT chunk_id, source, title, heading, content, metadata, "
            "bm25(chunks_fts) AS score FROM chunks_fts WHERE chunks_fts MATCH ? "
            "ORDER BY bm25(chunks_fts) LIMIT ?",
            [match, self.candidate_limit],
        )
        for row in rows:
            row["score"] = -float(row["score"])
            try:
                row["metadata"] = json.loads(row.get("metadata") or "{}")
            except json.JSONDecodeError:
                row["metadata"] = {}
        return rows

    def _semantic_candidates(self, query: str) -> list[dict[str, Any]]:
        if self.backend == "cloudflare":
            return [c for c in self._cloudflare_semantic(query) if c["score"] >= self.min_score]

        results = search(
            self.client,
            embed_query(query),
            limit=self.candidate_limit,
        )

        candidates = []
        for result in results:
            score = float(result.score)
            if score < self.min_score:
                continue

            payload = dict(result.payload or {})
            payload["score"] = score
            candidates.append(payload)

        return candidates

    def _keyword_candidates(self, query: str) -> list[dict[str, Any]]:
        if self.backend == "cloudflare":
            return self._cloudflare_keyword(query)

        return keyword_search(query, limit=self.candidate_limit)

    def retrieve(
        self,
        query: str,
    ) -> list[RetrievedChunk]:
        if self.backend == "local" and self.mode == "semantic" and DEFAULT_FTS_DB.is_file():
            # Hybrid and keyword modes check the same marker in keyword_search.
            with closing(get_connection(DEFAULT_FTS_DB)) as connection:
                check_sync(connection)
        semantic = self._semantic_candidates(query) if self.mode in ("hybrid", "semantic") else []
        keyword = self._keyword_candidates(query) if self.mode in ("hybrid", "keyword") else []

        fused: dict[str, dict[str, Any]] = {}

        for weight, kind, items in (
            (self.hybrid_weight, "semantic", semantic),
            (self.keyword_weight, "keyword", keyword),
        ):
            for rank, item in enumerate(items, start=1):
                key = _identity(item)
                entry = fused.setdefault(
                    key,
                    {"item": item, "score": 0.0, "semantic": None, "keyword": None},
                )
                entry["score"] += weight / (self.rrf_k + rank)
                entry[kind] = float(item.get("score", 0.0))

        if self.mode == "semantic":
            ranked = sorted(fused.values(), key=lambda e: e["semantic"], reverse=True)
        elif self.mode == "keyword":
            ranked = sorted(fused.values(), key=lambda e: e["keyword"], reverse=True)
        else:
            ranked = sorted(fused.values(), key=lambda e: e["score"], reverse=True)

        chunks = []
        for entry in ranked[: self.limit]:
            item = entry["item"]
            if self.mode == "semantic":
                score = entry["semantic"]
            elif self.mode == "keyword":
                score = entry["keyword"]
            else:
                score = entry["score"]

            chunks.append(
                RetrievedChunk(
                    score=float(score),
                    content=str(item.get("content", "")),
                    source=str(item.get("source", "")),
                    title=str(item.get("title", "")),
                    heading=item.get("heading") or None,
                    metadata=item.get("metadata") or {},
                    chunk_id=item.get("chunk_id"),
                    semantic_score=entry["semantic"],
                    keyword_score=entry["keyword"],
                )
            )

        return chunks
