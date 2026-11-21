from pathlib import Path

import pytest

from de_assistant.evaluation import (
    GoldenQuestion,
    RelevantSection,
    aggregate,
    evaluate,
    load_golden_set,
    normalize_source,
    score_question,
    validate_golden_set,
)
from de_assistant.ingestion.chunker import chunk_documents
from de_assistant.ingestion.loader import load_markdown_files
from de_assistant.ingestion.parser import parse_markdown

ROOT = Path(__file__).resolve().parents[1]


def question(*sections: tuple[str, str], qid: str = "q") -> GoldenQuestion:
    return GoldenQuestion(
        id=qid,
        question="?",
        lang="en",
        style="keyword",
        relevant=tuple(RelevantSection(file=f, heading=h) for f, h in sections),
    )


def test_normalize_source_handles_windows_and_posix() -> None:
    assert (
        normalize_source(r"knowledge\Data Modeling & dbt\01-a.md") == "Data Modeling & dbt/01-a.md"
    )
    assert normalize_source("/repo/knowledge/x/y.md") == "x/y.md"


def test_score_question_ranks_and_recall() -> None:
    q = question(("a.md", "Grain"), ("a.md", "Fact"))
    hits = [
        ("knowledge/b.md", "Grain"),  # wrong file
        ("knowledge/a.md", "Other"),  # right file, wrong section
        ("knowledge/a.md", "Grain là gì?"),  # relevant (prefix match)
        ("knowledge/a.md", "Grain là gì?"),  # second chunk of same section
        ("knowledge/a.md", "fact table"),  # relevant, case-insensitive
    ]

    result = score_question(q, hits)

    assert result.first_relevant_rank == 3
    assert result.first_file_rank == 2
    assert result.covered_at[3] == 1
    assert result.covered_at[5] == 2


def test_aggregate_metrics() -> None:
    q = question(("a.md", "X"))
    found_first = score_question(q, [("knowledge/a.md", "X")])
    found_fourth = score_question(q, [("knowledge/b.md", "X")] * 3 + [("knowledge/a.md", "X")])
    missed = score_question(q, [("knowledge/b.md", "X")])

    summary = aggregate([found_first, found_fourth, missed])

    assert summary["hit@1"] == pytest.approx(1 / 3)
    assert summary["hit@5"] == pytest.approx(2 / 3)
    assert summary["recall@5"] == pytest.approx(2 / 3)
    assert summary["mrr@10"] == pytest.approx((1 + 1 / 4 + 0) / 3)


def test_evaluate_reports_groups() -> None:
    q_en = question(("a.md", "X"), qid="1")
    q_vi = GoldenQuestion(
        id="2", question="?", lang="vi", style="paraphrase", relevant=q_en.relevant
    )

    summary, results = evaluate([q_en, q_vi], lambda _: [("knowledge/a.md", "X")])

    assert summary["hit@1"] == 1.0
    assert set(summary["by_lang"]) == {"en", "vi"}
    assert set(summary["by_style"]) == {"keyword", "paraphrase"}
    assert len(results) == 2


def test_validate_reports_missing_sections() -> None:
    q = question(("a.md", "Exists"), ("a.md", "Missing"))
    errors = validate_golden_set([q], [("knowledge/a.md", "Exists here")])
    assert errors == ["q: no chunk for a.md :: Missing"]


def test_golden_set_matches_knowledge_base() -> None:
    """Every expected section must exist, so editing knowledge/ can't silently break the eval."""
    questions = load_golden_set(ROOT / "eval" / "golden_set.yaml")
    documents = [d for p in load_markdown_files(ROOT / "knowledge") for d in parse_markdown(p)]
    chunks = [(c.source, c.heading) for c in chunk_documents(documents)]

    assert validate_golden_set(questions, chunks) == []
    assert len(questions) >= 50
    assert {q.lang for q in questions} == {"en", "vi"}
    assert {q.style for q in questions} == {"keyword", "paraphrase"}
