# Reference

Detailed usage moved out of the README. Commands assume `uv`; with a plain virtualenv drop the
`uv run` prefix.

## Knowledge base format

Knowledge lives in `knowledge/` as Markdown, optionally with YAML frontmatter:

```markdown
---
title: Change Data Capture
type: concept
domain: data-engineering
tags: [cdc, ingestion, streaming]
---

# Change Data Capture

Change Data Capture is a technique for identifying and propagating changes from a source database.
```

The Markdown is the source of truth. The parser splits each file at every heading into a section,
and the chunker splits long sections into pieces of at most 1,800 characters (200 characters of
overlap for hard splits). Each chunk keeps `source`, `title`, `heading` and the frontmatter as
metadata.

## Build the index

After adding or editing knowledge files:

```bash
uv run python scripts/build_index.py
```

This writes two generated indexes, both rebuildable and git-ignored:

| Index | Path | Used for |
|---|---|---|
| Qdrant (local mode), 384-dim cosine | `data/qdrant/` | semantic search |
| SQLite FTS5, `porter unicode61` tokenizer | `data/knowledge_fts.db` | keyword (BM25) search |

## Retrieval modes

`Retriever(limit=5, mode="hybrid")` supports three modes:

| Mode | What it does | `score` field |
|---|---|---|
| `semantic` | E5 query embedding → Qdrant nearest neighbours | cosine similarity |
| `keyword` | question terms OR-ed into an FTS5 query, ranked by BM25 | BM25 relevance (higher is better) |
| `hybrid` (default) | both lists fused with Reciprocal Rank Fusion | RRF score |

Hybrid parameters: `hybrid_weight` and `keyword_weight` (RRF weights, default 1.0 each), `rrf_k`
(default 60), `candidate_multiplier` (each side fetches `limit × 4` candidates), and `min_score`
(a cosine floor for semantic candidates only). Every returned chunk also carries `semantic_score`
and `keyword_score` (`None` when that side did not find it), which is useful for debugging.

## Inspection scripts

```bash
uv run python scripts/inspect_knowledge.py   # list knowledge files
uv run python scripts/inspect_parsing.py     # parsed sections
uv run python scripts/inspect_chunks.py      # chunks
uv run python scripts/inspect_embeddings.py  # embedding shape and sample values
uv run python scripts/inspect_context.py     # LLM context built from retrieved chunks
uv run python scripts/search_knowledge.py    # retrieval for one sample question
uv run python scripts/test_rag.py            # retrieval + prompt + MockLLM end to end
uv run python scripts/test_ollama.py         # one call to the local Ollama model
```

## Evaluation

```bash
uv run python scripts/eval_retrieval.py run --label after_fix   # needs a built index
uv run python scripts/eval_retrieval.py report                  # rewrites docs/evaluation.md + README block
uv run python scripts/eval_answers.py --model gemma4:e4b        # optional, needs Ollama
```

The golden set is `eval/golden_set.yaml`. `tests/test_evaluation.py` checks in CI that every
expected section still exists in `knowledge/`, so renaming a heading fails the build instead of
silently lowering the scores.

## API

```bash
uv run uvicorn de_assistant.api.main:app --reload --host 0.0.0.0 --port 8000
```

| Endpoint | Description |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `POST /ask` | body `{"question": "..."}` → `{"answer": "...", "sources": [{title, heading, source, score}]}` |
| `GET /docs` | Swagger UI |

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"What is the difference between OLTP and OLAP?"}'
```

With `LLM_PROVIDER=mock` (the default) the answer is a fixed mock string; the sources are real
retrieval results.

## LLM providers

```env
LLM_PROVIDER=mock        # default; no model needed
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:4b
```

`RAGService` depends only on the `LLMClient` protocol (`generate(prompt, system) -> str`), so
`MockLLM` and `OllamaLLM` are interchangeable and tests never need a running model.

## Tests and linting

```bash
uv run pytest                              # model-free suite, as in CI
DYLXN_RUN_MODEL_TESTS=1 uv run pytest      # also downloads E5 and runs the embedding tests
uv run ruff check . && uv run ruff format --check src tests scripts
```

## Scaffolds (not wired into the API)

These modules exist with unit tests but nothing in the API or scripts uses them yet:

- `assistant.py`: `AssistantService` with in-memory history, modes (ask, learn, compare, design,
  interview), prompt and citation helpers.
- `mcp/server.py`: a plain dataclass holding named tools; it does not use the MCP SDK and registers
  no tools.
- `knowledge_graph.py`: an in-memory entity/relation dictionary.
- `ui/streamlit_app.py`: a page that echoes the question; `streamlit` is not a dependency.

## Roadmap

- [x] Markdown ingestion, chunking, E5 embeddings, Qdrant, FTS5
- [x] Hybrid retrieval with RRF, retrieval golden set and metrics
- [x] Ollama client, provider factory, streaming generation
- [x] FastAPI `/health`, `/ask`
- [ ] Reranker (cross-encoder) evaluated against the same golden set
- [ ] Wire `min_score` and retrieval mode into settings and the API
- [ ] Source viewer and retrieval debugging panel in the UI
- [ ] Real MCP tools (search, ask) on the MCP SDK
- [ ] Knowledge graph only if it measurably helps relationship questions
