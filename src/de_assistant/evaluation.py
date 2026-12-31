"""
Retrieval evaluation against a hand-written golden set.

A golden question lists the knowledge sections that answer it as
(file relative to knowledge/, heading prefix). A retrieved chunk is relevant
when its file matches and its heading starts with the prefix (case-insensitive).
Long sections are split into several chunks; retrieving any of them covers the
section.

Metrics per mode (semantic, keyword, hybrid):
- hit@k    share of questions with at least one relevant chunk in the top k
- recall@k share of a question's relevant sections covered by the top k, averaged
- MRR@k    mean of 1 / rank of the first relevant chunk (0 when none in top k)
- file hit@k  hit@k when only the file has to match (coarser relevance)
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

Hit = tuple[str, str | None]  # (source path, heading) of one retrieved chunk
RetrieveFn = Callable[[str], list[Hit]]

KS = (1, 3, 5, 10)


@dataclass(frozen=True)
class RelevantSection:
    file: str
    heading: str

    def matches(self, source: str, heading: str | None) -> bool:
        return normalize_source(source) == self.file and (heading or "").casefold().startswith(
            self.heading.casefold()
        )

    def matches_file(self, source: str) -> bool:
        return normalize_source(source) == self.file


@dataclass(frozen=True)
class GoldenQuestion:
    id: str
    question: str
    lang: str
    style: str
    relevant: tuple[RelevantSection, ...]


@dataclass
class QuestionResult:
    id: str
    lang: str
    style: str
    first_relevant_rank: int | None
    first_file_rank: int | None
    covered_at: dict[int, int] = field(default_factory=dict)
    n_relevant: int = 0
    seconds: float = 0.0


def normalize_source(source: str) -> str:
    """Path relative to knowledge/, with forward slashes, on any OS."""
    parts = PurePosixPath(source.replace("\\", "/")).parts
    if "knowledge" in parts:
        parts = parts[parts.index("knowledge") + 1 :]
    return "/".join(parts)


def load_golden_set(path: Path) -> list[GoldenQuestion]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    questions = []
    seen: set[str] = set()
    for item in raw["questions"]:
        if item["id"] in seen:
            raise ValueError(f"Duplicate golden question id: {item['id']}")
        seen.add(item["id"])
        questions.append(
            GoldenQuestion(
                id=item["id"],
                question=item["question"],
                lang=item["lang"],
                style=item["style"],
                relevant=tuple(
                    RelevantSection(file=r["file"], heading=r["heading"]) for r in item["relevant"]
                ),
            )
        )
    return questions


def validate_golden_set(questions: Iterable[GoldenQuestion], chunks: Iterable[Hit]) -> list[str]:
    """Return one error per relevant section that matches no chunk in the index."""
    chunks = list(chunks)
    errors = []
    for question in questions:
        for section in question.relevant:
            if not any(section.matches(source, heading) for source, heading in chunks):
                errors.append(f"{question.id}: no chunk for {section.file} :: {section.heading}")
    return errors


def score_question(question: GoldenQuestion, hits: list[Hit]) -> QuestionResult:
    first_rank = None
    first_file_rank = None
    covered_rank: dict[int, int] = {}  # section index -> best rank

    for rank, (source, heading) in enumerate(hits, start=1):
        for index, section in enumerate(question.relevant):
            if section.matches(source, heading):
                covered_rank.setdefault(index, rank)
                if first_rank is None:
                    first_rank = rank
            if first_file_rank is None and section.matches_file(source):
                first_file_rank = rank

    return QuestionResult(
        id=question.id,
        lang=question.lang,
        style=question.style,
        first_relevant_rank=first_rank,
        first_file_rank=first_file_rank,
        covered_at={k: sum(1 for r in covered_rank.values() if r <= k) for k in KS},
        n_relevant=len(question.relevant),
    )


def aggregate(results: list[QuestionResult]) -> dict[str, Any]:
    n = len(results)
    if n == 0:
        return {"n": 0}

    def hit(k: int, attr: str = "first_relevant_rank") -> float:
        return sum(1 for r in results if (getattr(r, attr) or 10**9) <= k) / n

    return {
        "n": n,
        **{f"hit@{k}": hit(k) for k in KS},
        **{
            f"recall@{k}": statistics.fmean(r.covered_at[k] / r.n_relevant for r in results)
            for k in KS
        },
        "mrr@10": statistics.fmean(
            1 / r.first_relevant_rank
            if r.first_relevant_rank and r.first_relevant_rank <= 10
            else 0.0
            for r in results
        ),
        "file_hit@5": hit(5, "first_file_rank"),
        "latency_p50_ms": statistics.median(r.seconds for r in results) * 1000,
    }


def evaluate(
    questions: list[GoldenQuestion], retrieve: RetrieveFn
) -> tuple[dict[str, Any], list[QuestionResult]]:
    results = []
    for question in questions:
        started = time.perf_counter()
        hits = retrieve(question.question)
        elapsed = time.perf_counter() - started
        result = score_question(question, hits[: max(KS)])
        result.seconds = elapsed
        results.append(result)

    summary = aggregate(results)
    summary["by_style"] = {
        style: aggregate([r for r in results if r.style == style])
        for style in sorted({r.style for r in results})
    }
    summary["by_lang"] = {
        lang: aggregate([r for r in results if r.lang == lang])
        for lang in sorted({r.lang for r in results})
    }
    return summary, results


def verified_local_chunks(client, root: Path, db_path: Path = Path("data/knowledge_fts.db")):
    """Reject incomplete/stale local indexes before reporting scores or calling a model."""
    from contextlib import closing

    from de_assistant.ingestion.corpus import load_corpus
    from de_assistant.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL
    from de_assistant.retrieval.keyword_store import check_sync, get_connection, read_chunks
    from de_assistant.retrieval.vector_store import (
        chunk_payload,
        get_embedding_model_name,
        make_point_id,
        read_payloads,
    )

    corpus = load_corpus(root)
    if not corpus.chunks or corpus.failures:
        raise ValueError("Evaluation requires a nonempty, fully readable corpus.")
    if not db_path.is_file() or get_embedding_model_name(client) != DEFAULT_EMBEDDING_MODEL:
        raise ValueError("Missing local index or unexpected embedding model.")
    with closing(get_connection(db_path)) as connection:
        check_sync(connection)
    expected = {make_point_id(c.id): chunk_payload(c) for c in corpus.chunks}
    rows = read_chunks(db_path)
    if (
        len(expected) != len(corpus.chunks)
        or len(rows) != len(expected)
        or {make_point_id(r["chunk_id"]): r for r in rows} != expected
        or read_payloads(client) != expected
    ):
        raise ValueError(
            "Local indexes disagree with the current corpus. Rebuild before evaluation."
        )
    return corpus.chunks
