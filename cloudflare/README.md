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
