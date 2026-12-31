"""
Small answer-groundedness check with a local Ollama model.

    python scripts/eval_answers.py --model gemma4:e4b --every 10

For a fixed subset of golden questions (every Nth), retrieve with the hybrid
retriever, answer with the RAG prompt, then ask the model (temperature 0, JSON
output) whether every claim in the answer is supported by the retrieved context.
Writes eval/results/answers/groundedness.json; `eval_retrieval.py report` picks
it up. The judge is the generator model itself, so this is a smoke test for
obviously ungrounded answers, not a benchmark.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from de_assistant.config import settings  # noqa: E402
from de_assistant.evaluation import load_golden_set, verified_local_chunks  # noqa: E402
from de_assistant.llm.ollama import OllamaLLM  # noqa: E402
from de_assistant.rag import RAGService, ServiceUnavailableError  # noqa: E402
from de_assistant.retrieval.context import build_context  # noqa: E402
from de_assistant.retrieval.retriever import Retriever  # noqa: E402

JUDGE_SYSTEM = """You check whether an answer is grounded in a context.
Reply with JSON only: {"supported": true|false, "abstained": true|false, "unsupported_claims": [string]}.
- supported: true only if every factual claim in the answer is stated in or directly implied by the context.
- abstained: true if the answer says the context does not contain enough information.
- unsupported_claims: the claims not backed by the context (empty list if none).
Ignore citation markers like [Source 1] and formatting."""


def ollama(
    base_url: str, model: str, prompt: str, system: str, *, json_mode: bool, num_predict: int
) -> tuple[str, bool]:
    """Return (text, hit_token_limit).

    `think: False` matters for reasoning models such as gemma4: with thinking on,
    hidden reasoning used the whole num_predict budget and answers came back empty
    or cut off. num_ctx 8192 fits the 12,000-character context without silent
    truncation (Ollama's default here was 4096).
    """
    payload = {
        "model": model,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": num_predict, "num_ctx": 8192},
    }
    if json_mode:
        payload["format"] = "json"
    response = httpx.post(f"{base_url}/api/generate", json=payload, timeout=1800)
    response.raise_for_status()
    data = response.json()
    return data["response"], data.get("done_reason") == "length"


class EvalModel(OllamaLLM):
    truncated = False

    def generate(self, prompt: str, system: str | None = None) -> str:
        answer, self.truncated = ollama(
            self.base_url, self.model, prompt, system or "", json_mode=False, num_predict=600
        )
        if self.truncated:
            raise ValueError("Truncated answer")
        return answer


def judged_answer(retriever, question: str, model: EvalModel) -> dict:
    """Exercise the service gate first. Judge only the returned evidence in citation order."""
    started = time.perf_counter()
    model.truncated = False
    try:
        result = RAGService(retriever, model).ask(question)
    except ServiceUnavailableError:
        if not model.truncated:
            raise
        result = None
    elapsed = time.perf_counter() - started
    record = {
        "answer": result.answer if result else "",
        "sources": [f"{c.source} :: {c.heading}" for c in result.sources] if result else [],
        "supported": False,
        "abstained": result is not None and not result.sources,
        "unsupported_claims": [],
        "answer_truncated": model.truncated,
        "answer_seconds": round(elapsed, 2),
    }
    if not result or not result.sources:
        return record
    evidence = build_context(result.sources).text
    raw, clipped = ollama(
        model.base_url,
        model.model,
        f"Context:\n{evidence}\n\n---\n\nAnswer:\n{result.answer}\n\n---\n\nIs the answer grounded in the context?",
        JUDGE_SYSTEM,
        json_mode=True,
        num_predict=400,
    )
    try:
        verdict = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        verdict = None
    if (
        clipped
        or not isinstance(verdict, dict)
        or not isinstance(verdict.get("supported"), bool)
        or not isinstance(verdict.get("abstained"), bool)
        or not isinstance(verdict.get("unsupported_claims"), list)
        or not all(isinstance(x, str) for x in verdict["unsupported_claims"])
    ):
        record["unsupported_claims"] = ["<invalid judge output>"]
        return record
    record["unsupported_claims"] = verdict["unsupported_claims"]
    record["abstained"] = verdict["abstained"]
    record["supported"] = (
        verdict["supported"] and not verdict["abstained"] and not verdict["unsupported_claims"]
    )
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemma4:e4b")
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--every", type=int, default=10, help="use every Nth golden question")
    parser.add_argument("--limit", type=int, default=5, help="chunks retrieved per question")
    args = parser.parse_args()

    if args.limit <= 0 or args.every <= 0:
        parser.error("limit and every must be positive")
    questions = load_golden_set(ROOT / "eval" / "golden_set.yaml")[:: args.every]
    retriever = Retriever(limit=args.limit, mode="hybrid", backend="local")
    verified_local_chunks(retriever.client, ROOT / "knowledge")
    model = EvalModel(model=args.model, base_url=args.base_url)
    records = []
    for q in questions:
        records.append(
            {"id": q.id, "question": q.question, **judged_answer(retriever, q.question, model)}
        )
        print(
            f"{q.id}: supported={records[-1]['supported']} abstained={records[-1]['abstained']} "
            f"truncated={records[-1]['answer_truncated']} ({records[-1]['answer_seconds']:.1f}s)",
            flush=True,
        )

    output = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "generator": args.model,
        "judge": args.model,
        "retrieval_mode": "hybrid",
        "grounding_mode": settings.grounding_mode,
        "summary": {
            "n": len(records),
            "supported": sum(r["supported"] for r in records),
            "abstained": sum(r["abstained"] for r in records),
            "truncated": sum(r["answer_truncated"] for r in records),
            "empty": sum(not r["answer"].strip() for r in records),
            "answer_latency_p50_s": statistics.median(r["answer_seconds"] for r in records),
        },
        "records": records,
    }
    out = ROOT / "eval" / "results" / "answers" / "groundedness.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
