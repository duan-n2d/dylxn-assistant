"""
Run the retrieval evaluation and regenerate docs/evaluation.md.

    python scripts/eval_retrieval.py run --label after_fix
    python scripts/eval_retrieval.py report

`run` needs a built index (python scripts/build_index.py). It writes
eval/results/<label>.json. `report` reads every results file and rewrites
docs/evaluation.md and the RESULTS block in README.md. Numbers are never typed
by hand.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "eval" / "golden_set.yaml"
RESULTS = ROOT / "eval" / "results"
DOC = ROOT / "docs" / "evaluation.md"
README = ROOT / "README.md"

MODES = ("semantic", "keyword", "hybrid")
# Ordered for the report; any other label is listed after these.
LABEL_ORDER = ("before_fix", "hybrid_fix", "chunk_id_fix")


def git_revision() -> str:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "src"], cwd=ROOT, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{sha}{'+dirty' if dirty else ''}"


def run(label: str) -> None:
    sys.path.insert(0, str(ROOT / "src"))

    from de_assistant.evaluation import evaluate, load_golden_set, validate_golden_set
    from de_assistant.ingestion.chunker import chunk_documents
    from de_assistant.ingestion.loader import load_markdown_files
    from de_assistant.ingestion.parser import parse_markdown
    from de_assistant.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL, embed_query
    from de_assistant.retrieval.keyword_store import keyword_search
    from de_assistant.retrieval.retriever import Retriever
    from de_assistant.retrieval.vector_store import search

    questions = load_golden_set(GOLDEN)

    documents = [
        doc for path in load_markdown_files(ROOT / "knowledge") for doc in parse_markdown(path)
    ]
    chunks = chunk_documents(documents)
    errors = validate_golden_set(questions, [(c.source, c.heading) for c in chunks])
    if errors:
        raise SystemExit("Golden set does not match the knowledge base:\n" + "\n".join(errors))

    k = 10
    retriever = Retriever(limit=k)  # owns the only local Qdrant client
    embed_query("warm up")  # load the model before timing anything

    def semantic(question: str):
        points = search(retriever.client, embed_query(question), limit=k)
        return [
            ((p.payload or {}).get("source", ""), (p.payload or {}).get("heading")) for p in points
        ]

    def keyword(question: str):
        return [
            (row["source"], row["heading"] or None) for row in keyword_search(question, limit=k)
        ]

    def hybrid(question: str):
        return [(chunk.source, chunk.heading) for chunk in retriever.retrieve(question)]

    output = {
        "label": label,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_revision(),
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
        "n_questions": len(questions),
        "n_chunks": len(chunks),
        "modes": {},
    }
    for mode, fn in zip(MODES, (semantic, keyword, hybrid), strict=True):
        summary, per_question = evaluate(questions, fn)
        output["modes"][mode] = {
            "summary": summary,
            "questions": [asdict(result) for result in per_question],
        }
        print(
            f"{mode:9s} hit@5={summary['hit@5']:.3f} recall@5={summary['recall@5']:.3f} mrr@10={summary['mrr@10']:.3f}"
        )

    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{label}.json"
    path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")


# --- report ------------------------------------------------------------------


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def load_runs() -> list[dict]:
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*.json"))]
    runs = [r for r in runs if "modes" in r]
    order = {label: i for i, label in enumerate(LABEL_ORDER)}
    return sorted(runs, key=lambda r: (order.get(r["label"], len(order)), r["label"]))


def main_table(runs: list[dict]) -> list[str]:
    lines = [
        "| Run | Mode | hit@1 | hit@3 | hit@5 | recall@5 | MRR@10 | file hit@5 | p50 latency |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for run_ in runs:
        for mode in MODES:
            s = run_["modes"][mode]["summary"]
            lines.append(
                f"| {run_['label']} | {mode} | {pct(s['hit@1'])} | {pct(s['hit@3'])} | {pct(s['hit@5'])} "
                f"| {pct(s['recall@5'])} | {s['mrr@10']:.3f} | {pct(s['file_hit@5'])} | {s['latency_p50_ms']:.0f} ms |"
            )
    return lines


def breakdown(run_: dict, key: str) -> list[str]:
    groups = sorted(run_["modes"]["hybrid"]["summary"][key])
    header = "| Mode | " + " | ".join(f"{g} hit@5 | {g} MRR" for g in groups) + " |"
    lines = [header, "|---|" + "---|" * (2 * len(groups))]
    for mode in MODES:
        s = run_["modes"][mode]["summary"][key]
        cells = " | ".join(f"{pct(s[g]['hit@5'])} | {s[g]['mrr@10']:.3f}" for g in groups)
        lines.append(f"| {mode} | {cells} |")
    counts = ", ".join(f"{g}: {run_['modes']['hybrid']['summary'][key][g]['n']}" for g in groups)
    lines.append("")
    lines.append(f"Questions per group: {counts}.")
    return lines


def paired(run_: dict, a: str, b: str, k: int = 5) -> str:
    def ranks(mode: str) -> dict[str, int | None]:
        return {q["id"]: q["first_relevant_rank"] for q in run_["modes"][mode]["questions"]}

    ra, rb = ranks(a), ranks(b)

    def in_top(rank: int | None) -> bool:
        return rank is not None and rank <= k

    gained = sorted(q for q in ra if in_top(ra[q]) and not in_top(rb[q]))
    lost = sorted(q for q in ra if in_top(rb[q]) and not in_top(ra[q]))
    return (
        f"{a} vs {b} (hit@{k}): {a} finds {len(gained)} question(s) {b} misses"
        f"{' (' + ', '.join(gained) + ')' if gained else ''}; "
        f"misses {len(lost)} that {b} finds{' (' + ', '.join(lost) + ')' if lost else ''}."
    )


def answers_section() -> list[str]:
    path = RESULTS / "answers" / "groundedness.json"
    if not path.exists():
        return [
            "## Answer groundedness",
            "",
            "Not run for this report. `python scripts/eval_answers.py` needs a local Ollama model.",
        ]
    data = json.loads(path.read_text(encoding="utf-8"))
    s = data["summary"]
    return [
        "## Answer groundedness (small LLM-judge check)",
        "",
        f"Run {data['run_at']} with generator `{data['generator']}` and judge `{data['judge']}`, "
        f"retrieval `{data['retrieval_mode']}`, on {s['n']} golden questions.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Answers judged fully supported by retrieved context | {s['supported']}/{s['n']} ({pct(s['supported'] / s['n'])}) |",
        f"| Answers that say the context is insufficient | {s['abstained']}/{s['n']} |",
        f"| Answers cut off by the token limit | {s.get('truncated', 0)}/{s['n']} |",
        f"| Empty answers | {s.get('empty', 0)}/{s['n']} |",
        f"| Median answer latency | {s['answer_latency_p50_s']:.1f} s |",
        "",
        "The judge is the same small local model as the generator, run with temperature 0 and a strict",
        "yes/no rubric. Treat this as a smoke test for obvious ungrounded answers, not a benchmark.",
    ]


def report() -> None:
    runs = load_runs()
    if not runs:
        raise SystemExit("No results in eval/results; run `eval_retrieval.py run` first.")
    latest = runs[-1]

    doc = [
        "# Retrieval evaluation",
        "",
        "<!-- Generated by scripts/eval_retrieval.py report. Do not edit by hand. -->",
        "",
        "## Method",
        "",
        f"- **Golden set:** [`eval/golden_set.yaml`](../eval/golden_set.yaml), {latest['n_questions']} questions "
        "written by reading the knowledge base (not by querying the system). Half Vietnamese, half English; "
        "each tagged `paraphrase` (avoids the section's wording) or `keyword` (names the exact term).",
        "- **Relevance:** a chunk is relevant when its file matches and its section heading starts with the "
        "expected heading. A question can have several relevant sections.",
        f"- **Index:** {latest['n_chunks']} chunks from `knowledge/`, embeddings `{latest['embedding_model']}`.",
        "- **Metrics:** hit@k (at least one relevant chunk in the top k), recall@k (share of relevant sections "
        "covered), MRR@10, and file hit@5 (only the file has to match). Latency is the median per query on a "
        "laptop CPU with the model loaded; other jobs shared the CPU, so treat it as an order of magnitude.",
        "",
        "## Results",
        "",
        *main_table(runs),
        "",
        *(f"- `{r['label']}`: commit `{r['git']}`, run {r['run_at']}." for r in runs),
        "",
        "`+dirty` marks a run made from a working tree with uncommitted changes (the harness or the fix "
        "being measured). Each fix was committed right after its run; `git log` shows the order.",
        "",
        f"- {paired(latest, 'hybrid', 'semantic')}",
        f"- {paired(latest, 'hybrid', 'keyword')}",
        "",
        f"### By question style ({latest['label']})",
        "",
        *breakdown(latest, "by_style"),
        "",
        f"### By language ({latest['label']})",
        "",
        *breakdown(latest, "by_lang"),
        "",
        *answers_section(),
        "",
        "## Limits",
        "",
        "- The golden set was written from the knowledge base and has not been checked by an "
        "independent annotator, so questions may echo the documents' wording. Paraphrase questions "
        "reduce that bias, not remove it.",
        f"- {latest['n_questions']} questions: one question is {100 / latest['n_questions']:.1f} points of hit@k. "
        "Differences of a few points are noise.",
        "- Fusion weights are the RRF defaults (equal weights, k=60). They were not tuned on this set, so the "
        "hybrid numbers are not fitted to it.",
        "",
    ]
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text("\n".join(doc), encoding="utf-8")

    block = [
        "<!-- RESULTS:START -->",
        f"Retrieval on {latest['n_questions']} hand-written questions (Vietnamese and English) "
        f"over {latest['n_chunks']} chunks. Full method and breakdowns: [docs/evaluation.md](docs/evaluation.md).",
        "",
        "| Run | Mode | hit@5 | recall@5 | MRR@10 |",
        "|---|---|---|---|---|",
    ]
    shown = runs if len(runs) <= 2 else [runs[0], runs[-1]]
    for run_ in shown:
        for mode in MODES:
            m = run_["modes"][mode]["summary"]
            block.append(
                f"| {run_['label']} | {mode} | {pct(m['hit@5'])} | {pct(m['recall@5'])} | {m['mrr@10']:.3f} |"
            )
    if len(runs) > 2:
        block.append("")
        block.append(
            "Intermediate runs (one fix at a time) are in [docs/evaluation.md](docs/evaluation.md)."
        )
    block.append("<!-- RESULTS:END -->")

    readme = README.read_text(encoding="utf-8")
    start, end = readme.find("<!-- RESULTS:START -->"), readme.find("<!-- RESULTS:END -->")
    if start != -1 and end != -1:
        readme = readme[:start] + "\n".join(block) + readme[end + len("<!-- RESULTS:END -->") :]
        README.write_text(readme, encoding="utf-8")
    print(f"wrote {DOC.relative_to(ROOT)}" + (" and README results block" if start != -1 else ""))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="evaluate retrieval and save eval/results/<label>.json")
    run_parser.add_argument("--label", default="latest")
    sub.add_parser("report", help="rewrite docs/evaluation.md and the README results block")
    args = parser.parse_args()

    if args.command == "run":
        run(args.label)
    else:
        report()


if __name__ == "__main__":
    main()
