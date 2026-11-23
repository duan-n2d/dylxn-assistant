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

from de_assistant.evaluation import load_golden_set  # noqa: E402
from de_assistant.llm.prompts import SYSTEM_PROMPT, build_user_prompt  # noqa: E402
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemma4:e4b")
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--every", type=int, default=10, help="use every Nth golden question")
    parser.add_argument("--limit", type=int, default=5, help="chunks retrieved per question")
    args = parser.parse_args()

    questions = load_golden_set(ROOT / "eval" / "golden_set.yaml")[:: args.every]
    retriever = Retriever(limit=args.limit, mode="hybrid")

    records = []
    for q in questions:
        chunks = retriever.retrieve(q.question)
        context = build_context(chunks)

        started = time.perf_counter()
        answer, truncated = ollama(
            args.base_url,
            args.model,
            build_user_prompt(question=q.question, context=context.text),
            SYSTEM_PROMPT,
            json_mode=False,
            num_predict=600,
        )
        answer_seconds = time.perf_counter() - started

        verdict_raw, _ = ollama(
            args.base_url,
            args.model,
            f"Context:\n{context.text}\n\n---\n\nAnswer:\n{answer}\n\n---\n\nIs the answer grounded in the context?",
            JUDGE_SYSTEM,
            json_mode=True,
            num_predict=400,
        )
        try:
            verdict = json.loads(verdict_raw)
        except json.JSONDecodeError:
            verdict = {
                "supported": False,
                "abstained": False,
                "unsupported_claims": ["<judge returned invalid JSON>"],
            }

        records.append(
            {
                "id": q.id,
                "question": q.question,
                "answer": answer,
                "sources": [f"{c.source} :: {c.heading}" for c in chunks],
                "supported": bool(verdict.get("supported")),
                "abstained": bool(verdict.get("abstained")),
                "unsupported_claims": verdict.get("unsupported_claims", []),
                "answer_truncated": truncated,
                "answer_seconds": round(answer_seconds, 2),
            }
        )
        print(
            f"{q.id}: supported={records[-1]['supported']} abstained={records[-1]['abstained']} "
            f"truncated={truncated} ({answer_seconds:.1f}s)",
            flush=True,
        )

    output = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "generator": args.model,
        "judge": args.model,
        "retrieval_mode": "hybrid",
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
