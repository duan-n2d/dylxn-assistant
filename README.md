# Dylxn Assistant

[![ci](https://github.com/duan-n2d/dylxn-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/duan-n2d/dylxn-assistant/actions/workflows/ci.yml)

A local-first RAG assistant over a knowledge base on data engineering and AI engineering, written in
Markdown and optionally YAML or CSV: multilingual E5 embeddings in Qdrant, BM25 in SQLite FTS5,
Reciprocal Rank Fusion, FastAPI, and a pluggable LLM (Ollama or a mock). By default nothing leaves the
laptop and nothing needs an API key; it can also run on Cloudflare (see Run modes).

## Problem

The knowledge base is written in Vietnamese with English technical terms (`HNSW`, `dbt snapshot`,
`profiles.yml`, `DSPy`). Questions arrive in both languages. Embedding search handles paraphrases
("revenue doubles after a join") but can miss exact terms; keyword search finds exact terms but
misses paraphrases. The assistant needs both, and a way to show with numbers which retrieval setup
actually finds the right section.

## Results

<!-- RESULTS:START -->
Retrieval on 60 hand-written questions (Vietnamese and English) over 281 chunks. Full method and breakdowns: [docs/evaluation.md](docs/evaluation.md).

| Run | Mode | hit@5 | recall@5 | MRR@10 |
|---|---|---|---|---|
| before_fix | semantic | 80.0% | 79.2% | 0.662 |
| before_fix | keyword | 0.0% | 0.0% | 0.000 |
| before_fix | hybrid | 80.0% | 79.2% | 0.662 |
| chunk_id_fix | semantic | 78.3% | 77.5% | 0.660 |
| chunk_id_fix | keyword | 78.3% | 76.7% | 0.707 |
| chunk_id_fix | hybrid | 90.0% | 88.3% | 0.802 |

Intermediate runs (one fix at a time) are in [docs/evaluation.md](docs/evaluation.md).
<!-- RESULTS:END -->

`before_fix` is the original code; `chunk_id_fix` is the current code. Two bugs were fixed between
them:

1. **The keyword path contributed nothing.** SQLite's `bm25()` returns negative scores (more
   negative is better) and the fusion code clamped them to 0. It also AND-ed every question word,
   so most questions matched no chunk. Keyword search now OR-s the terms and flips the BM25 sign,
   and hybrid mode fuses by rank with RRF, so cosine similarity (0 to 1) and BM25 (unbounded) never
   share a scale. On the same index: hybrid hit@5 80.0% → 91.7%, MRR 0.662 → 0.806.
2. **Repeated headings overwrote each other.** Four "Grain" sections in one file shared a chunk id,
   so the vector index held 278 of 281 chunks. Ids are now unique; restoring those sections cost
   one question in hit@5 (91.7% → 90.0%), because they now compete for a grain-related question.

## Architecture

```mermaid
flowchart LR
    MD[("knowledge/<br/>.md .yaml .csv")] --> P[Parser<br/>section per heading,<br/>YAML entry or CSV rows]
    P --> C[Chunker<br/>≤1,800 chars]
    C --> E[E5 multilingual-small<br/>384-dim]
    E --> Q[("Qdrant<br/>local, cosine")]
    C --> F[("SQLite FTS5<br/>BM25")]

    U[Question] --> R{Retriever<br/>semantic · keyword · hybrid}
    Q --> R
    F --> R
    R -- "RRF top-k" --> CB[Context builder<br/>citations, 12k chars]
    CB --> L[LLMClient<br/>Ollama or Mock]
    L --> API[FastAPI /ask<br/>answer + sources]

    G[("eval/golden_set.yaml<br/>60 questions")] -.-> EV[eval_retrieval.py<br/>hit@k · recall@k · MRR]
    R -.-> EV
```

## Quickstart

Requires Python 3.12+. With [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/duan-n2d/dylxn-assistant.git && cd dylxn-assistant
uv sync
uv run python scripts/build_index.py          # downloads E5 once, builds Qdrant + FTS5
uv run python scripts/search_knowledge.py     # hybrid retrieval for a sample question
# Keep the same private machine token in both local shells.
export APP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run uvicorn de_assistant.api.main:app --port 8000
curl -X POST localhost:8000/ask -H "Authorization: Bearer $APP_TOKEN" -H "Content-Type: application/json" \
  -d '{"question":"Snowflake schema khác star schema thế nào?"}'
```

Or with pip: `python -m venv .venv`, activate it, then `pip install -e . --group dev`.

`LLM_PROVIDER=mock` is the default. Its uncited placeholder now yields an abstention with empty sources. Set
`LLM_PROVIDER=ollama` and `OLLAMA_MODEL` in `.env` (see `.env.example`) for generated answers.

The private FastAPI server requires a randomly generated machine token (at least 32 printable
ASCII characters). Keep it on loopback. The [Worker owner login](cloudflare/README.md#owner-login)
uses a separate verified Access identity and PIN.

Reproduce the evaluation:

```bash
uv run python scripts/eval_retrieval.py run --label after_fix
uv run python scripts/eval_retrieval.py report
uv run pytest                                 # model-free suite, same as CI
```

More commands, the API, retrieval parameters and the roadmap: [docs/reference.md](docs/reference.md).

## Run modes

Pick one with `APP_MODE` in `.env` (see `.env.example`):

| `APP_MODE` | Embeddings / vectors / keyword | Answers | Needs |
|---|---|---|---|
| `local` (default) | E5 + Qdrant + SQLite on this machine | mock or Ollama | nothing else |
| `hybrid` | Workers AI + Vectorize + D1 over REST (no torch) | `mock`, `ollama`, `openai` or `cloudflare` | a Cloudflare API token |
| `cloudflare` | the Worker in [cloudflare/](cloudflare/README.md) serves everything | Workers AI | `wrangler deploy` |

The Cloudflare index uses a different embedding model (bge-m3, 1024-dim) from the local one, so it is
built separately with `scripts/build_cloudflare_index.py`; pushes to `main` do this automatically once
the `CLOUDFLARE_API_TOKEN` secret exists. Setup and details: [cloudflare/README.md](cloudflare/README.md).

## Design decisions

- **`knowledge/` is the source of truth.** Both indexes are generated and git-ignored. `build_index.py`
  embeds only new and changed chunks and removes the ones whose text is gone.
- **RRF instead of a weighted score sum.** Fusing by rank (`1 / (60 + rank)` per list) avoids
  calibrating cosine against BM25. Weights stay at the RRF defaults and were not tuned on the golden
  set, so the reported hybrid numbers are not fitted to it.
- **OR-ed, quoted keyword terms.** BM25's IDF already down-weights common words, so OR keeps recall
  while rare terms decide the rank. Quoting each term neutralises FTS5 syntax in user input.
- **Section-level relevance in the golden set.** Each question names the file and heading that
  answer it, written by reading the documents rather than by looking at what the system returns. A
  CI test fails if a heading is renamed and a golden answer no longer exists.
- **Pluggable LLM, mock by default.** `RAGService` depends on a small `LLMClient` protocol, so tests
  and CI never need a model server, and the model can change without touching retrieval.
- **Local-first.** E5 multilingual-small runs on CPU, Qdrant runs in embedded mode, Ollama serves the
  model. No hosted service is required.

## Honest limits

- The golden set was written for this repo from the knowledge base and has not been checked by an
  independent annotator, so questions may echo the documents' wording. Paraphrase questions reduce
  that bias; they don't remove it. With 60 questions, one question moves hit@k by 1.7 points.
- No reranker yet. A cross-encoder is the next step and should be judged on the same golden set.
- The answer-groundedness check (see [docs/evaluation.md](docs/evaluation.md)) uses one small local
  model as both generator and judge, on 6 questions (CPU-only, about two minutes per answer). It
  catches obviously ungrounded answers; it is not a benchmark. The model sometimes answers an
  English question in Vietnamese when the retrieved context is Vietnamese.
- `min_score` and the retrieval mode are constructor parameters only; the API always uses hybrid
  with no threshold.
- `assistant.py` (modes, history), `mcp/server.py`, `knowledge_graph.py` and the Streamlit page are
  tested scaffolds that the API does not use yet. Details in [docs/reference.md](docs/reference.md).

## License

MIT. The knowledge base is personal study notes.
