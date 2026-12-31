"""What /ask does when a dependency fails or finds nothing. No model, no network."""

import importlib
import logging
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from de_assistant import cloudflare
from de_assistant.config import settings
from de_assistant.llm.ollama import OllamaLLM
from de_assistant.llm.openai_compat import OpenAICompatLLM
from de_assistant.rag import NO_EVIDENCE_ANSWER, RAGService
from de_assistant.retrieval import retriever as retriever_module
from de_assistant.retrieval.retriever import RetrievedChunk


class StubRetriever:
    def __init__(self, contents: list[str]) -> None:
        self.chunks = [
            RetrievedChunk(0.9, text, "knowledge/a.md", "A", "Grain", {}) for text in contents
        ]

    def retrieve(self, _question: str) -> list[RetrievedChunk]:
        return self.chunks


class RecordingLLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str, system: str | None = None) -> str:
        self.prompts.append(prompt)
        return "Grain is one row per order. [Source 1]"


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    """The real app, started in an empty folder: there is no index."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "app_mode", "local")
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "app_token", "synthetic-owner-api-token-for-tests")
    monkeypatch.delitem(sys.modules, "de_assistant.api.main", raising=False)
    module = importlib.import_module("de_assistant.api.main")
    yield module
    module.retriever.client.close()
    sys.modules.pop("de_assistant.api.main", None)


def ask(api, question: str = "Grain là gì?") -> httpx.Response:
    return TestClient(api.app, raise_server_exceptions=False).post(
        "/ask",
        json={"question": question},
        headers={"Authorization": "Bearer synthetic-owner-api-token-for-tests"},
    )


def test_answer_with_sources(api) -> None:
    api.rag = RAGService(StubRetriever(["Grain is one row per order."]), RecordingLLM())

    response = ask(api, "What is Grain?")

    assert response.status_code == 200
    assert response.json()["answer"] == "Grain is one row per order. [Source 1]"
    assert response.json()["sources"][0]["source"] == "knowledge/a.md"


def test_no_evidence_is_said_without_asking_the_model(api) -> None:
    llm = RecordingLLM()
    api.rag = RAGService(StubRetriever([]), llm)

    response = ask(api)

    assert response.status_code == 200
    assert response.json() == {"answer": NO_EVIDENCE_ANSWER, "sources": []}
    assert llm.prompts == []


def connection_refused(*_args, **_kwargs):
    raise httpx.ConnectError("connection refused by 10.0.0.7")


def timeout(*_args, **_kwargs):
    raise httpx.ReadTimeout("timed out on 10.0.0.7")


def reply(status: int, **kwargs):
    request = httpx.Request("POST", "http://10.0.0.7/api/generate")
    return lambda *_args, **_kwargs: httpx.Response(status, request=request, **kwargs)


@pytest.mark.parametrize(
    "post",
    [
        pytest.param(connection_refused, id="not-running"),
        pytest.param(timeout, id="timeout"),
        pytest.param(reply(404, json={"error": "model 'private' not found"}), id="unknown-model"),
        pytest.param(reply(500, text="private stack trace"), id="server-error"),
        pytest.param(reply(200, text="<html>private proxy</html>"), id="not-json"),
        pytest.param(
            reply(200, json={"response": "partial [Source 1]", "done_reason": "length"}),
            id="clipped",
        ),
        pytest.param(reply(200, json={"private": 1}), id="unexpected-json"),
    ],
)
def test_provider_failure_is_a_503_and_nobody_else_is_asked(api, monkeypatch, caplog, post) -> None:
    """The prompt holds the user's documents, so it must not go to a second provider."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError("another provider was called")

    called: list[str] = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: called.append(url) or post(url, **kw))
    monkeypatch.setattr(settings, "openai_api_key", "key")
    monkeypatch.setattr(OpenAICompatLLM, "generate", forbidden)
    monkeypatch.setattr(cloudflare, "_call", forbidden)
    api.rag = RAGService(
        StubRetriever(["one row per order"]), OllamaLLM(base_url="http://localhost:11434")
    )

    with caplog.at_level(logging.ERROR):
        response = ask(api)

    assert response.status_code == 503
    assert "language model is unavailable" in response.json()["detail"]
    assert "private" not in response.text and "10.0.0.7" not in response.text
    assert called == ["http://localhost:11434/api/generate"]
    assert "Could not answer" in caplog.text
    assert "private" not in caplog.text and "10.0.0.7" not in caplog.text


@pytest.mark.parametrize("answer", ["", "  \n", None])
def test_empty_answer_is_a_503(api, answer) -> None:
    """A reasoning model can spend all its output tokens before it answers."""
    llm = RecordingLLM()
    llm.generate = lambda prompt, system=None: answer
    api.rag = RAGService(StubRetriever(["one row per order"]), llm)

    response = ask(api)

    assert response.status_code == 503
    assert "output token limit" in response.json()["detail"]


def test_retrieval_failure_does_not_leak_its_reason(api) -> None:
    retriever = StubRetriever([])
    retriever.retrieve = lambda _question: connection_refused()
    api.rag = RAGService(retriever, RecordingLLM())

    response = ask(api)

    assert response.status_code == 503
    assert "10.0.0.7" not in response.text
    # The same text is shown in both modes, so it has to be right in both.
    assert "APP_MODE=local" in response.text and "APP_MODE=hybrid" in response.text


def test_missing_keyword_index_is_a_503(api, monkeypatch) -> None:
    monkeypatch.setattr(api.retriever, "_semantic_candidates", lambda _query: [])

    assert ask(api).status_code == 503


def test_missing_index_is_a_503_that_says_what_to_do(api, monkeypatch) -> None:
    monkeypatch.setattr(retriever_module, "embed_query", lambda _query: [0.1] * 384)

    response = ask(api)

    assert response.status_code == 503
    assert "scripts/build_index.py" in response.json()["detail"]
