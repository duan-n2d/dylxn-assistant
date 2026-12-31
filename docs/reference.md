# Reference

Detailed usage moved out of the README. Commands assume `uv`; with a plain virtualenv drop the
`uv run` prefix.

## Knowledge base format

Knowledge lives in `knowledge/` as Markdown, YAML (`.yaml`, `.yml`) or CSV files. Markdown can have
YAML frontmatter:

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

The files are the source of truth. The parser splits each Markdown file at every heading into a section,
and the chunker splits long sections into pieces of at most 1,800 characters (200 characters of
overlap for hard splits). Each chunk keeps `source`, `title`, `heading` and the frontmatter as
metadata. `source` is the path from `knowledge/` with forward slashes, and the chunk id is built from
it, the heading and the position, so ids are the same on Windows and Linux.

YAML and CSV are for structured knowledge such as dbt schemas, data contracts, glossaries and column
mappings:

- **YAML** keeps the original text, comments included. A document of at most 1,800 characters is one
  chunk. A larger one is split into one chunk per top-level entry, or per item when the entry is a list
  of mappings (heading `models › fct_orders`); short top-level values are grouped. Longer sections are
  cut into parts and every part repeats the heading. Custom tags are kept as text and never executed.
- **CSV** needs a header row. The delimiter can be a comma, semicolon, tab or `|`, and it has to fit
  every row. If more than one fits, the file is rejected; add a first line such as `sep=;` (Excel
  understands it too) to say which one it is. Each row becomes `column: value` lines without the blank
  cells, and rows are grouped to about 1,000 characters (heading `rows 2-9`, numbered as in a
  spreadsheet). A row with more or fewer cells than the header rejects the file, because its values
  would end up under the wrong column. When the header itself contains a second delimiter, for example
  `Name;Value (kg, m)`, add the `sep=` line: a broken row could otherwise make the wrong one fit. A
  rendered row longer than 1,800 characters or a table expanding beyond 8 million characters
  rejects the file to preserve column labels.

Do not put files with passwords or keys in `knowledge/`. The index is local, but retrieved text is part
of the prompt, so a hosted `LLM_PROVIDER` receives it. `scripts/build_cloudflare_index.py` uploads
Markdown files only. Linked files and local directory junctions are excluded. Markdown frontmatter
aliases are rejected to prevent repeated expansion. Keep the knowledge root trusted.

## Build the index

After adding, editing or deleting knowledge files:

```bash
uv run python scripts/build_index.py
```

This updates two generated indexes, both rebuildable and git-ignored:

| Index | Path | Used for |
|---|---|---|
| Qdrant (local mode), 384-dim cosine | `data/qdrant/` | semantic search |
| SQLite FTS5, `porter unicode61` tokenizer | `data/knowledge_fts.db` | keyword (BM25) search |

The build is incremental. It compares the chunks with what Qdrant already holds, embeds the new and
changed ones, and deletes the ones whose file or section is gone. A run with no changes does not load
the embedding model. After an interruption during vector changes,
local Retriever requests fail until a successful rerun commits the keyword rows and clears
the sync marker. If a file becomes unreadable during recovery, its last committed SQLite
copy takes precedence over partial vector batches. Everything is embedded again when
the index was built with another embedding model or by a version that did not record the model.

Stop the API first: the embedded Qdrant allows one process at a time, and the API reads the index when
it starts.

What the build does with files it cannot use as they are:

| File | Result |
|---|---|
| Cannot be parsed, is not UTF-8, or is larger than 1 MB | Listed as `FAILED` with the reason; the other files are indexed; its last good version stays searchable; exit code 1 |
| Below a folder that cannot be opened | The folder is listed as `FAILED`; its files stay searchable as they were; exit code 1 |
| Same bytes as another file | Indexed once, under the first path in sorted order; the copy is listed |
| No text | Listed as empty |
| Hidden (`.obsidian/`, `.draft.md`) | Skipped |

A file that was indexed only through its identical copy has no last good version of its own: if it
breaks in the same step in which the copy is deleted, its text leaves the index until it is fixed.

If `knowledge/` is missing, cannot be read or has nothing to index, the build stops with exit code 1
and leaves the index as it was. This includes intentionally deleting or emptying the last indexed file:
the previous text may still be searchable. A failed indexing run is not an erasure operation. Do not
interpret a missing or unreadable directory as confirmation that the stored data should be cleared.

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

Use an independent private machine token in both client and server environments.
Generate at least 32 random bytes encoded as printable ASCII. Keep this server private.

```bash
uv run uvicorn de_assistant.api.main:app --reload --host 127.0.0.1 --port 8000
```

| Endpoint | Description |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `POST /ask` | body `{"question": "..."}` → `{"answer": "...", "sources": [{title, heading, source, score, chunk_id, excerpt}]}` |
| `GET /docs` | Swagger UI |

```bash
curl -X POST http://localhost:8000/ask \
  -H "Authorization: Bearer $APP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"What is the difference between OLTP and OLAP?"}'
```

The default mock has no citation. It exercises abstention with an empty source list.
Only cited excerpts are returned for accepted answers.

| Status | Meaning |
|---|---|
| 200 | Answer or bilingual abstention. No generation when no evidence fits. |
| 401 | Missing or incorrect API bearer credential |
| 503 | Missing or invalid APP_TOKEN, unavailable index or model, or empty or explicitly truncated generation |

A failed provider is never replaced by another one: the prompt contains your documents, so where it is
sent is decided only by the settings.

The "nothing found" answer covers an empty result only. Semantic search returns the nearest chunks for
any question, so for an off-topic question the API still depends on the prompt rule that tells the LLM
to say when the context is not enough.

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
