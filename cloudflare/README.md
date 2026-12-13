# Cloudflare version

A Worker (Hono, TypeScript) that answers questions over the same `knowledge/` notes:

| Part | Local mode | Cloudflare |
|---|---|---|
| Embeddings | `multilingual-e5-small` (384-dim) | Workers AI `@cf/baai/bge-m3` (1024-dim) |
| Vectors | Qdrant (embedded) | Vectorize index `dylxn-knowledge` |
| Keyword (BM25) | SQLite FTS5 | D1 FTS5 table `chunks_fts` |
| LLM | mock / Ollama / OpenAI-compatible | Workers AI `@cf/google/gemma-4-26b-a4b-it` |

Retrieval is identical (OR-ed keyword terms, hybrid fusion by RRF, k=60), but the embedding models differ, so
the indexes are not interchangeable and scores are not comparable with the local ones.

Endpoints: `GET /` (small page), `GET /health`, `POST /ask` with `{"question": "..."}`.
If the Worker has an `APP_TOKEN` secret, `/ask` needs `Authorization: Bearer <token>`.

## One-time setup (already done for this repo's account)

```bash
cd cloudflare && npm install
npx wrangler login
npx wrangler d1 create dylxn_assistant          # copy database_id into wrangler.jsonc
npx wrangler vectorize create dylxn-knowledge --dimensions=1024 --metric=cosine
npm run db:migrate:remote
```

## Deploy

Automatic: add the repository secrets `CLOUDFLARE_API_TOKEN` (Workers Scripts Edit, D1 Edit, Vectorize Edit,
Workers AI Read), `CLOUDFLARE_ACCOUNT_ID`, and optionally `APP_TOKEN`. Every push to `main` runs
[deploy.yml](../.github/workflows/deploy.yml): migrate D1, deploy the Worker, then reload the index.

Manual:

```bash
cd cloudflare && npm run deploy
# from the repo root, with CLOUDFLARE_* set in .env:
uv run python scripts/build_cloudflare_index.py
```

Re-run the index script whenever `knowledge/` changes or you change `EMBEDDING_MODEL`.
Workers AI model names get renamed and retired; if `/ask` fails, check `npx wrangler ai models list`.

## Hybrid mode (this machine, Cloudflare backends)

Set `APP_MODE=hybrid` and the `CLOUDFLARE_*` variables in `.env`, then `uv run uvicorn de_assistant.api.main:app`.
Queries embed through Workers AI and read Vectorize and D1 over the REST API, so torch is never loaded.
Add `LLM_PROVIDER=cloudflare` to answer with Workers AI too, or keep `ollama` / `openai` for the answer.

### Demo model picker and access

The default Cloudflare model uses the Workers AI binding; no provider API key
is entered in the browser. A short-lived, single-use invite opens a cookie
session. The old Bearer APP_TOKEN remains supported for API clients.

Temporary named Gemini/OpenRouter profiles are stored only in the current tab.
For durable options, set the Worker Secret MODEL_PROFILES to an array of
objects such as:

    [{"id":"gemini-personal","name":"Gemini cá nhân","provider":"gemini","model":"<Gemini model ID>","key":"<provider API key>"}]

Use provider `gemini` or `openrouter` and a unique id. Never commit real keys.
The list endpoint returns profile metadata, never secrets. Selecting any
external profile sends the question and retrieved passages to that provider;
the provider's pricing and quotas apply.

### Vietnamese retrieval evaluation

Run `node eval/measure-retrieval.mjs` with Node 24+ to replay the actual
selection code. The fixture uses four synthetic notes (two are distractors
for the public demo's original examples), 24 labeled retrieval cases,
real bge-m3/BGE reranker scores, and an in-memory SQLite FTS5 index. The
eight `validation` cases were added after the selection rules were frozen.
This measures the set of sources included in the prompt, not whether the
LLM's answer is correct. The small sample is not a production benchmark.
The demo enables the optional `RERANK_MODEL`; ambiguous or failed rerank
results only use the conservative vector fallback.

### Open Dylxn on another device

In a signed-in browser, select **Mở trên thiết bị khác** and create a
single-use link. Either copy it or choose the phone's share sheet; do not
post it publicly. Open it on the other device and press **Mở phiên Dylxn**.
The link lasts at most five minutes and the new device inherits the
original session's expiration, rather than receiving a new seven days.
The operation requires the signed-in browser's cookie (not an API token).

### Demo study library

`python3 eval/sync-demo-kb.py` previews the allowlisted sections in
`eval/demo-knowledge.json`. The selected notes cover Graph Engineer,
Knowledge Graph, GraphRAG, SCD, keys and ETL/ELT. To apply on the demo, use
the isolated demo Wrangler login and add `--apply`. The script pins the
demo account and both resource IDs, adds content-addressed rows, and never
deletes existing demo or study rows. Do not use the production reindex
script to seed this demo. Allow time for Vectorize to process the mutation.

### Versioned knowledge release (demo)

The system keeps the existing Cloudflare components:

    Markdown -> curated manifest -> Workers AI embeddings
                                -> D1 text + release membership
                                -> Vectorize namespace for that release
    verify D1 digest + all Vectorize IDs -> switch one active D1 pointer
    /ask -> read pointer once -> same release for FAQ, FTS and Vectorize

Use the isolated demo Wrangler login. From this directory:

    python3 eval/publish-demo-kb.py status
    python3 eval/publish-demo-kb.py stage
    python3 eval/publish-demo-kb.py verify <printed-release-id>   # resume waiting if still staged
    python3 eval/publish-demo-kb.py activate <printed-release-id>
    python3 eval/publish-demo-kb.py rollback

Stage and activate are separate. Each release has an immutable manifest hash,
its own vector IDs and namespace, and a readiness check on both stores.
Activation compares the current pointer before committing so simultaneous
changes do not silently overwrite each other. Rollback re-verifies and selects
the previous release, when one exists; first activation has no previous
managed release. The namespace verification cap prevents accumulating more
than three snapshots without explicit retirement. This script never
deletes content. Do not run the standalone unversioned seeder against an
active versioned demo.

### Isolated retrieval and operational QA

Each verified release has its own lexical FTS5 table as well as its Vectorize
namespace. This keeps SQLite's BM25 document statistics independent while
another release is being prepared. Existing release-managed deployments should
run `python3 eval/publish-demo-kb.py backfill-search <active-id>` before
deploying a Worker that uses isolated lexical tables. The backfill is
append-only and does not activate data.

The Worker tracks semantic and lexical lookup separately; it can use a
remaining branch if relevance is established, but returns an availability
error rather than declaring “no source” when neither branch can establish that.
`Server-Timing` and the optional `ASK_TELEMETRY=1` event expose per-stage
durations and outcomes without logging question text or credentials. The stage
budgets bound how long the handler waits; an already-dispatched binding call
may still complete in Cloudflare.

See [release controls](ops/RELEASES.md),
[QA checklist](../docs/dylxn-demo-hardening-qa.md), and the
[answer quality rubric](eval/answer-quality.md).
