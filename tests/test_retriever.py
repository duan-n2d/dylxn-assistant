from functools import partial
from pathlib import Path
from unittest.mock import patch

import pytest

from de_assistant.retrieval.keyword_store import (
    build_match_query,
    get_connection,
    index_chunks,
    keyword_search,
)
from de_assistant.retrieval.retriever import RRF_K, Retriever

PATCH = "de_assistant.retrieval.retriever."


class FakeResult:
    def __init__(self, chunk_id: str, score: float, heading: str = "OLAP"):
        self.score = score
        self.payload = {
            "chunk_id": chunk_id,
            "content": f"Content of {chunk_id}",
            "source": "knowledge/test.md",
            "title": "Data Modeling",
            "heading": heading,
            "metadata": {"domain": "data-engineering"},
        }


def keyword_row(chunk_id: str, score: float) -> dict:
    return {
        "chunk_id": chunk_id,
        "content": f"Content of {chunk_id}",
        "source": "knowledge/test.md",
        "title": "Data Modeling",
        "heading": "",
        "metadata": {},
        "score": score,
    }


def run(retriever_kwargs: dict, semantic: list, keyword: list, query: str = "q"):
    with (
        patch(PATCH + "embed_query", return_value=[0.1, 0.2]) as embed,
        patch(PATCH + "get_client"),
        patch(PATCH + "search", return_value=semantic) as search,
        patch(PATCH + "keyword_search", return_value=keyword) as kw,
    ):
        results = Retriever(**retriever_kwargs).retrieve(query)
    return results, embed, search, kw


def test_semantic_mode_returns_cosine_scores_in_order() -> None:
    results, _, _, kw = run(
        {"mode": "semantic"},
        [FakeResult("a", 0.91), FakeResult("b", 0.80)],
        [],
    )

    assert [r.chunk_id for r in results] == ["a", "b"]
    assert results[0].score == pytest.approx(0.91)
    assert results[0].heading == "OLAP"
    kw.assert_not_called()


def test_keyword_mode_does_not_embed() -> None:
    results, embed, search, _ = run(
        {"mode": "keyword"},
        [],
        [keyword_row("k1", 7.5), keyword_row("k2", 3.0)],
    )

    assert [r.chunk_id for r in results] == ["k1", "k2"]
    assert results[0].score == pytest.approx(7.5)
    assert results[0].heading is None
    embed.assert_not_called()
    search.assert_not_called()


def test_hybrid_keeps_keyword_only_matches() -> None:
    """Regression: keyword-only hits used to be scored 0 and fall off the list."""
    results, _, _, _ = run(
        {"limit": 3},
        [FakeResult("a", 0.9), FakeResult("b", 0.8), FakeResult("c", 0.7)],
        [keyword_row("kw-only", 12.0)],
    )

    ids = [r.chunk_id for r in results]
    assert "kw-only" in ids
    kw_only = results[ids.index("kw-only")]
    assert kw_only.score == pytest.approx(1 / (RRF_K + 1))
    assert kw_only.keyword_score == pytest.approx(12.0)
    assert kw_only.semantic_score is None


def test_hybrid_ranks_chunks_found_by_both_first() -> None:
    results, _, _, _ = run(
        {"limit": 5},
        [FakeResult("a", 0.95), FakeResult("b", 0.90)],
        [keyword_row("b", 9.0), keyword_row("c", 8.0)],
    )

    assert results[0].chunk_id == "b"
    assert results[0].score == pytest.approx(1 / (RRF_K + 2) + 1 / (RRF_K + 1))
    assert {r.chunk_id for r in results} == {"a", "b", "c"}


def test_hybrid_weights_shift_the_ranking() -> None:
    semantic = [FakeResult("a", 0.95)]
    keyword = [keyword_row("c", 8.0)]

    sem_heavy, _, _, _ = run({"hybrid_weight": 2.0}, semantic, keyword)
    kw_heavy, _, _, _ = run({"keyword_weight": 2.0}, semantic, keyword)

    assert sem_heavy[0].chunk_id == "a"
    assert kw_heavy[0].chunk_id == "c"


def test_min_score_filters_semantic_candidates_only() -> None:
    results, _, _, _ = run(
        {"min_score": 0.5},
        [FakeResult("low", 0.30)],
        [keyword_row("kw", 1.0)],
    )

    assert [r.chunk_id for r in results] == ["kw"]


def test_unknown_mode_rejected() -> None:
    with patch(PATCH + "get_client"), pytest.raises(ValueError):
        Retriever(mode="fuzzy")  # type: ignore[arg-type]


# --- keyword store against a real SQLite FTS5 index ------------------------


@pytest.fixture
def fts_db(tmp_path: Path) -> Path:
    db = tmp_path / "fts.db"
    index_chunks(
        [
            {
                "chunk_id": "olap",
                "source": "k/1.md",
                "title": "Modeling",
                "heading": "OLAP",
                "content": "OLAP systems serve analytical workloads with large scans.",
            },
            {
                "chunk_id": "hnsw",
                "source": "k/2.md",
                "title": "Vectors",
                "heading": "HNSW",
                "content": "HNSW builds a layered graph; ef_search trades recall for speed.",
            },
            {
                "chunk_id": "grain",
                "source": "k/3.md",
                "title": "Modeling",
                "heading": "Grain",
                "content": "Grain is what one row of a fact table represents.",
            },
        ],
        db_path=db,
    )
    return db


def test_keyword_search_matches_when_not_every_term_is_present(fts_db: Path) -> None:
    # "OLTP", "versus" and "differences" are in no chunk; with AND semantics
    # this returned nothing.
    results = keyword_search("OLTP versus OLAP differences", limit=5, db_path=fts_db)

    assert [r["chunk_id"] for r in results] == ["olap"]


def test_keyword_scores_are_positive_and_descending(fts_db: Path) -> None:
    results = keyword_search("HNSW graph recall analytical", limit=5, db_path=fts_db)

    scores = [r["score"] for r in results]
    assert results[0]["chunk_id"] == "hnsw"
    assert all(score > 0 for score in scores)
    assert scores == sorted(scores, reverse=True)


def test_missing_or_empty_keyword_index_is_an_error(tmp_path: Path) -> None:
    """Regression: a missing file was created empty and hybrid became semantic only."""
    db = tmp_path / "fts.db"

    with pytest.raises(RuntimeError, match="not found"):
        keyword_search("grain", db_path=db)
    assert not db.exists()

    get_connection(db).close()
    with pytest.raises(RuntimeError, match="empty"):
        keyword_search("grain", db_path=db)


def test_no_match_in_a_filled_keyword_index_is_not_an_error(fts_db: Path) -> None:
    assert keyword_search("kubernetes", db_path=fts_db) == []


def test_match_query_neutralises_fts_syntax() -> None:
    assert build_match_query('NEAR(a b) AND "x" OR -y*') == ('"near" OR "and" OR "or"')
    assert build_match_query("?? !") is None
    assert build_match_query("") is None


def test_hybrid_end_to_end_with_real_keyword_index(fts_db: Path) -> None:
    """A chunk only BM25 finds must surface in hybrid results."""
    # Semantic search alone fills the top 3 without the HNSW chunk.
    semantic = [
        FakeResult("olap", 0.82),
        FakeResult("grain", 0.80),
        FakeResult("other", 0.79),
    ]

    with (
        patch(PATCH + "embed_query", return_value=[0.1]),
        patch(PATCH + "get_client"),
        patch(PATCH + "search", return_value=semantic),
        patch(PATCH + "keyword_search", partial(keyword_search, db_path=fts_db)),
    ):
        results = Retriever(limit=3).retrieve("HNSW ef_search")

    ids = [r.chunk_id for r in results]
    assert "hnsw" in ids
    assert "other" not in ids
    hnsw = results[ids.index("hnsw")]
    assert hnsw.keyword_score is not None and hnsw.keyword_score > 0
