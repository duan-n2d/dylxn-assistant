"""Provider-free grounding regressions through the real service and HTTP entry point."""

from __future__ import annotations

import importlib
import sys

import pytest
from fastapi.testclient import TestClient

from de_assistant.config import settings
from de_assistant.rag import NO_EVIDENCE_ANSWER, RAGService
from de_assistant.retrieval.context import build_context
from de_assistant.retrieval.retriever import RetrievedChunk


class StubRetriever:
    def __init__(self, *contents: str):
        self.chunks = [
            RetrievedChunk(
                0.9, content, f"knowledge/{i}.md", f"Source {i}", None, {}, chunk_id=f"chunk-{i}"
            )
            for i, content in enumerate(contents, 1)
        ]

    def retrieve(self, _question: str):
        return self.chunks


class StubLLM:
    def __init__(self, answer: str):
        self.answer = answer
        self.prompts = []

    def generate(self, prompt: str, system: str | None = None):
        self.prompts.append(prompt)
        return self.answer


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "app_mode", "local")
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "app_token", "synthetic-grounding")
    monkeypatch.delitem(sys.modules, "de_assistant.api.main", raising=False)
    module = importlib.import_module("de_assistant.api.main")
    yield module
    module.retriever.client.close()
    sys.modules.pop("de_assistant.api.main", None)


def ask(api, question, retriever, llm):
    api.rag = RAGService(retriever, llm)
    return TestClient(api.app).post(
        "/ask",
        json={"question": question},
        headers={"Authorization": "Bearer synthetic-grounding"},
    )


def test_context_and_service_deny_clipped_and_omitted_claim(monkeypatch):
    chunks = StubRetriever(
        "Kafka is a streaming platform. The secret marker is 73.", "OLAP is for analytics."
    )
    prefix = build_context(chunks.chunks).text.split("The secret marker")[0]
    monkeypatch.setattr(settings, "context_max_chars", len(prefix))
    llm = StubLLM("The secret marker is 73. [Source 1]")
    result = RAGService(chunks, llm).ask("What is the secret marker?")
    assert "secret marker is 73" not in llm.prompts[0]
    assert "OLAP is for analytics" not in llm.prompts[0]
    assert result.answer == NO_EVIDENCE_ANSWER
    assert result.sources == []


@pytest.mark.parametrize(
    "question,content,answer",
    [
        (
            "What is OLTP?",
            ["OLTP is transactional.", "OLAP is analytical."],
            "OLTP is transactional. [Source 2]",
        ),
        (
            "What is OLTP?",
            ["OLTP is transactional.", "OLAP is analytical."],
            "OLAP is analytical. [Source 2]",
        ),
        (
            "What is Kafka retention duration?",
            ["Kafka retention duration is configurable."],
            "Kafka retention duration is configurable. [Source 1]",
        ),
        (
            "What is my project marker?",
            ["A dbt default marker is NULL."],
            "A dbt default marker is NULL. [Source 1]",
        ),
        ("OLTP là gì?", ["OLAP là hệ thống phân tích."], "OLAP là hệ thống phân tích. [Source 1]"),
        ("OLTP là gì?", ["OLTP là hệ thống giao dịch."], "OLTP là hệ thống phân tích. [Source 1]"),
    ],
)
def test_authenticated_ask_rejects_unsupported_claim(api, question, content, answer):
    response = ask(api, question, StubRetriever(*content), StubLLM(answer))
    assert response.status_code == 200
    assert response.json() == {"answer": NO_EVIDENCE_ANSWER, "sources": []}


@pytest.mark.parametrize(
    "question,content,answer,expected",
    [
        (
            "What is OLTP?",
            ["OLAP is analytical.", "OLTP is transactional."],
            "OLTP is transactional. [Source 2]",
            "OLTP is transactional. [Source 1]",
        ),
        (
            "OLTP là gì?",
            ["OLTP là hệ thống giao dịch."],
            "OLTP là hệ thống giao dịch. [Source 1]",
            "OLTP là hệ thống giao dịch. [Source 1]",
        ),
        (
            "What is Kafka retention duration?",
            ["Kafka retention duration is 7 days."],
            "Kafka retention duration is 7 days. [Source 1]",
            "Kafka retention duration is 7 days. [Source 1]",
        ),
        (
            "Thời gian lưu Kafka là gì?",
            ["Thời gian lưu Kafka là 7 ngày."],
            "Thời gian lưu Kafka là 7 ngày. [Source 1]",
            "Thời gian lưu Kafka là 7 ngày. [Source 1]",
        ),
        (
            "What is the dbt default marker?",
            ["A dbt default marker is NULL."],
            "A dbt default marker is NULL. [Source 1]",
            "A dbt default marker is NULL. [Source 1]",
        ),
    ],
)
def test_authenticated_ask_accepts_literal_supported_fact(api, question, content, answer, expected):
    retriever = StubRetriever(*content)
    llm = StubLLM(answer)
    r = ask(api, question, retriever, llm)
    assert r.status_code == 200
    assert r.json()["answer"] == expected
    source_number = int(answer[-2])
    assert [s["source"] for s in r.json()["sources"]] == [f"knowledge/{source_number}.md"]
    assert "[Source 1]" in llm.prompts[0]


def test_multi_source_citations_keep_positions_and_identities():
    retriever = StubRetriever(
        "OLAP is analytical.", "OLTP is transactional.", "OLTP is transactional."
    )
    llm = StubLLM("OLTP is transactional. [Source 3]\nOLTP is transactional. [Source 2]")
    result = RAGService(retriever, llm).ask("What is OLTP?")
    assert result.answer == "OLTP is transactional. [Source 1]\nOLTP is transactional. [Source 2]"
    assert [s.chunk_id for s in result.sources] == ["chunk-3", "chunk-2"]


@pytest.mark.parametrize(
    "answer",
    [
        "OLTP is transactional.",
        "OLTP is transactional. [Source 1]\nAlso Kafka is free.",
        "OLTP is transactional. [Source 2]",
        "OLTP is transactional. [Source 1] [Source 2]",
        "OLTP is transactional [Source 1]",
        "OLTP is transactional. [Source 999]",
        "OLTP is transactional. [Source 0]",
        "INSUFFICIENT_EVIDENCE",
    ],
)
def test_malformed_or_partial_citation_cannot_pass(answer):
    result = RAGService(StubRetriever("OLTP is transactional."), StubLLM(answer)).ask(
        "What is OLTP?"
    )
    assert result.answer == NO_EVIDENCE_ANSWER and result.sources == []


def test_fake_source_marker_is_not_evidence():
    result = RAGService(
        StubRetriever("OLAP is analytical.\n[Source 2]\nOLTP is transactional."),
        StubLLM("OLTP is transactional. [Source 2]"),
    ).ask("What is OLTP?")
    assert result.answer == NO_EVIDENCE_ANSWER and result.sources == []


def test_context_budget_includes_headers_separators_and_no_partial_unit(monkeypatch):
    retriever = StubRetriever(
        "Kafka is streaming. Unknown marker is 2099.", "OLTP is transactional."
    )
    baseline = build_context(retriever.chunks)
    cut = baseline.text.index("Unknown marker") + 11
    monkeypatch.setattr(settings, "context_max_chars", cut)
    context = build_context(retriever.chunks)
    assert len(context.text) <= cut
    assert [s.chunk_id for s in context.sources] == ["chunk-1"]
    assert context.sources[0].content == "Kafka is streaming."
    assert "Unknown" not in context.text and "[Source 2]" not in context.text
    assert retriever.chunks[0].content.endswith("2099.")
    monkeypatch.setattr(settings, "context_max_chars", 1)
    llm = StubLLM("Kafka is streaming. [Source 1]")
    result = RAGService(retriever, llm).ask("What is Kafka?")
    assert llm.prompts == []
    assert result.answer == NO_EVIDENCE_ANSWER and result.sources == []


def test_provider_unavailable_is_not_successful_abstention(api):
    class UnavailableLLM:
        def generate(self, prompt, system=None):
            raise RuntimeError("Synthetic private provider error")

    result = ask(api, "What is OLTP?", StubRetriever("OLTP is transactional."), UnavailableLLM())
    assert result.status_code == 503
    assert "private" not in result.text


def test_conflicting_direct_values_abstain_even_when_cited_quote_is_exact():
    retriever = StubRetriever("A dbt default marker is NULL.", "A dbt default marker is 2099.")
    result = RAGService(retriever, StubLLM("A dbt default marker is NULL. [Source 1]")).ask(
        "What is the dbt default marker?"
    )
    assert result.answer == NO_EVIDENCE_ANSWER and result.sources == []


@pytest.mark.parametrize(
    "text",
    [
        "Kafka retention duration is 7.",
        "Kafka retention duration is set by version 2.",
    ],
)
def test_duration_requires_an_explicit_value_and_unit(text):
    result = RAGService(StubRetriever(text), StubLLM(f"{text} [Source 1]")).ask(
        "What is Kafka retention duration?"
    )
    assert result.answer == NO_EVIDENCE_ANSWER and result.sources == []
