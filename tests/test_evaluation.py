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


@pytest.fixture
def answer_eval(monkeypatch):
    import importlib

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("eval_answers")


def test_eval_grades_only_cited_excerpts_in_response_order(answer_eval, monkeypatch):
    from de_assistant.retrieval.retriever import RetrievedChunk

    monkeypatch.setattr(answer_eval.settings, "grounding_mode", "citation")
    chunks = [RetrievedChunk(1, text, text, "X", None, {}) for text in ("unrelated", "fact")]
    prompts = []

    def stub(_url, _model, prompt, *args, **kwargs):
        prompts.append(prompt)
        if kwargs["json_mode"]:
            return '{"supported":true,"abstained":false,"unsupported_claims":[]}', False
        return "fact [Source 2]", False

    monkeypatch.setattr(answer_eval, "ollama", stub)
    retriever = type("Fixed", (), {"retrieve": lambda self, q: chunks})()
    row = answer_eval.judged_answer(retriever, "What is X?", answer_eval.EvalModel())
    assert row["supported"] and row["answer"] == "fact [Source 1]"
    assert "unrelated" in prompts[0] and "unrelated" not in prompts[1]
    assert "[Source 2]" not in prompts[1]


@pytest.mark.parametrize(
    "generation,judge,abstained",
    [
        (("X is good [Source 2]", False), None, True),
        (("X is good [Source 1]", True), None, False),
        (
            ("X is good [Source 1]", False),
            ('{"supported":"false","abstained":false,"unsupported_claims":[]}', False),
            False,
        ),
        (
            ("X is good [Source 1]", False),
            ('{"supported":true,"abstained":false,"unsupported_claims":[]}', True),
            False,
        ),
        (("X is good [Source 1]", False), ("[]", False), False),
    ],
)
def test_eval_never_rewards_bad_gate_or_judge(
    answer_eval, monkeypatch, generation, judge, abstained
):
    from de_assistant.retrieval.retriever import RetrievedChunk

    monkeypatch.setattr(answer_eval.settings, "grounding_mode", "citation")
    chunks = [RetrievedChunk(1, "X is good", "x", "title", None, {})]
    retriever = type("Fixed", (), {"retrieve": lambda self, q: chunks})()
    monkeypatch.setattr(
        answer_eval, "ollama", lambda *a, **kw: judge if kw["json_mode"] else generation
    )
    row = answer_eval.judged_answer(retriever, "What is X?", answer_eval.EvalModel())
    assert not row["supported"]
    assert row["abstained"] is abstained
    assert row["answer_truncated"] is generation[1]


def test_eval_entrypoints_local_with_synthetic_index(answer_eval, tmp_path, monkeypatch):
    import json
    import sys
    from contextlib import closing

    import eval_retrieval

    from de_assistant.ingestion.corpus import load_corpus
    from de_assistant.retrieval import embeddings, retriever
    from de_assistant.retrieval.indexer import sync_index
    from de_assistant.retrieval.vector_store import get_client

    monkeypatch.chdir(tmp_path)
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    (knowledge / "test.md").write_text("# Track\n\nTrack is blue.", encoding="utf-8")
    with closing(get_client()) as client:
        sync_index(client, load_corpus(knowledge), embed=lambda texts: [[1.0, 0.0] for _ in texts])
    golden = tmp_path / "eval" / "golden_set.yaml"
    golden.parent.mkdir()
    golden.write_text(
        "questions:\n- id: unit\n  question: What is Track?\n  lang: en\n  style: keyword\n  relevant: [{file: test.md, heading: Track}]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(answer_eval.settings, "app_mode", "hybrid")
    monkeypatch.setattr(answer_eval.settings, "grounding_mode", "strict")
    for module in (answer_eval, eval_retrieval):
        monkeypatch.setattr(module, "ROOT", tmp_path)
    for module in (embeddings, retriever):
        monkeypatch.setattr(module, "embed_query", lambda q: [1.0, 0.0])
    monkeypatch.setattr(eval_retrieval, "git_revision", lambda: "fixture")
    monkeypatch.setattr(eval_retrieval, "GOLDEN", golden)
    out = golden.parent / "results"
    monkeypatch.setattr(eval_retrieval, "RESULTS", out)

    def generation(*args, **kwargs):
        if kwargs["json_mode"]:
            return '{"supported":true,"abstained":false,"unsupported_claims":[]}', False
        assert "strict evidence mode" in args[3]
        return "Track is blue. [Source 1]", False

    monkeypatch.setattr(answer_eval, "ollama", generation)
    monkeypatch.setattr(sys, "argv", ["eval_answers.py"])
    answer_eval.main()
    answers = json.loads((out / "answers" / "groundedness.json").read_text())
    assert answers["summary"]["supported"] == 1
    assert answers["grounding_mode"] == "strict"
    eval_retrieval.run("fixture")
    scores = json.loads((out / "fixture.json").read_text())
    assert all(m["summary"]["hit@1"] == 1 for m in scores["modes"].values())
