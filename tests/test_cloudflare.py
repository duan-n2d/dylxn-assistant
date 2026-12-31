import json

import httpx

from de_assistant import cloudflare
from de_assistant.config import settings
from de_assistant.retrieval.retriever import Retriever


def _configure(monkeypatch) -> None:
    monkeypatch.setattr(settings, "cloudflare_account_id", "acc")
    monkeypatch.setattr(settings, "cloudflare_api_token", "tok")
    monkeypatch.setattr(settings, "cloudflare_d1_database_id", "db")


def test_vector_id_is_short_and_stable() -> None:
    value = cloudflare.vector_id("x" * 500)
    assert len(value) == 32
    assert value == cloudflare.vector_id("x" * 500)


def test_embed_calls_workers_ai(monkeypatch) -> None:
    _configure(monkeypatch)
    seen = {}

    def fake_request(method, url, headers, timeout, **kwargs):
        seen.update(method=method, url=url, headers=headers, json=kwargs["json"])
        return httpx.Response(
            200,
            json={"success": True, "result": {"data": [[0.1, 0.2]]}},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(httpx, "request", fake_request)

    assert cloudflare.embed(["hi"]) == [[0.1, 0.2]]
    assert seen["url"].endswith("/accounts/acc/ai/run/@cf/baai/bge-m3")
    assert seen["headers"] == {"Authorization": "Bearer tok"}
    assert seen["json"] == {"text": ["hi"]}


def test_error_status_raises(monkeypatch) -> None:
    _configure(monkeypatch)
    monkeypatch.setattr(
        httpx,
        "request",
        lambda method, url, **kw: httpx.Response(
            401, json={"success": False}, request=httpx.Request(method, url)
        ),
    )
    try:
        cloudflare.embed(["hi"])
        raise AssertionError("Expected CloudflareError")
    except cloudflare.CloudflareError as exc:
        assert "401" in str(exc)


def test_hybrid_retriever_fuses_cloudflare_results(monkeypatch) -> None:
    sem_row = {
        "chunk_id": "a",
        "source": "a.md",
        "title": "A",
        "heading": "H",
        "content": "alpha",
        "metadata": "{}",
    }
    kw_row = {**sem_row, "chunk_id": "b", "title": "B", "content": "beta", "score": -3.0}

    monkeypatch.setattr(cloudflare, "embed", lambda texts, model=None: [[0.0]])
    monkeypatch.setattr(
        cloudflare,
        "vectorize_query",
        lambda vector, top_k: [{"score": 0.9, "metadata": {"chunk_id": "a"}}],
    )

    def fake_d1(sql, params=None):
        return [dict(sem_row)] if "IN (" in sql else [dict(kw_row)]

    monkeypatch.setattr(cloudflare, "d1_query", fake_d1)

    results = Retriever(limit=5, backend="cloudflare").retrieve("alpha beta")

    assert {r.chunk_id for r in results} == {"a", "b"}
    by_id = {r.chunk_id: r for r in results}
    assert by_id["a"].semantic_score == 0.9
    assert by_id["b"].keyword_score == 3.0
    assert json.dumps(by_id["a"].metadata) == "{}"


def test_incomplete_workers_ai_answer_rejected(monkeypatch):
    import pytest

    monkeypatch.setattr(
        cloudflare,
        "_call",
        lambda *a, **kw: {"response": "partial [Source 1]", "finish_reason": "length"},
    )
    with pytest.raises(RuntimeError, match="Incomplete"):
        cloudflare.chat([])
