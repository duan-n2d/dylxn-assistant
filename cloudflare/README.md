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

## Owner login

The shell and health endpoint are public. The PIN form appears only after the Worker
verifies an owner assertion. Protect the entire site with a dedicated owner-only
Cloudflare Access policy and disable bypass routes. Every protected request also
requires a valid Cf-Access-Jwt-Assertion at the Worker. A raw identity header, an
old app token, a session cookie alone and old invite links grant no access.

Before rollout, apply migration 0007_owner.sql after earlier migrations to the
intended isolated D1 database. Configure these two runtime secrets privately.

- **OWNER_ACCESS** holds a JSON object with fields **origin** (exact HTTPS
  origin without a trailing slash), **issuer** (https://<team>.cloudflareaccess.com),
  **audience** (dedicated application AUD), **subject** (owner sub), **email** (exact
  owner identity), and **jwk** (an object containing the trusted public RSA verification
  key with kid, kty, n and e). Obtain pins through trusted administration. Never use
  a request's key or a private key. Verify the expected type=app and RS256 assertions
  with real Access before release. Tokens must have iat and exp and be at most 24 hours
  old. Rotate the pinned key when Access rotates. An unknown key blocks login.
- **OWNER_PIN** is a private, independently chosen random four-character ASCII digit
  string. Leading zeros count. There is no default. Never put it in tracked files,
  public variables, links, logs or browser storage. The reserved development value
  1991 requires LOCAL_DEVELOPMENT=1 and an exact HTTPS localhost or 127.0.0.1 origin.
  Even that path requires a valid signed owner assertion. Use synthetic identities
  and isolated storage for tests.

POST /session accepts JSON with a string pin. Only five attempts, successful or
unsuccessful, are admitted before a one-hour quiet period per D1 database. A new
login replaces the previous session. GET /models and POST /ask require both the
owner assertion and the Secure, HttpOnly, SameSite=Strict host cookie. Sessions
expire after 30 minutes or at the login assertion's expiry, whichever comes first.
POST /logout revokes the session in D1. Every POST needs a matching Origin and
application/json. Sign in independently on each device. The old pairing route
has been removed. Missing configuration or inaccessible auth storage blocks access.

Standard model responses marked verification=citation_only have checked citation
references and compacted excerpts. The legacy grounded boolean alone cannot
establish semantic support. Independent verification has its own passed status.

## Build and release

Use Node 24 from the Worker package root, `cloudflare/`. Run `npm ci --include=dev`
then `npm run build` for type checking, the placeholder demo dry run and
`npm run check:preview`. The latter checks the binding-free Preview locally
with locked Wrangler and workerd. Only the shell and health check are public.
Valid same-origin requests to protected routes should return 503.

See [Workers Builds settings](ops/RELEASES.md#workers-builds-for-branch-previews)
for the separate **remote** Preview command. Keep PR checks in place. The legacy
[workflow](../.github/workflows/deploy.yml) remains manual and plan-only.
The [demo release](ops/RELEASES.md#manually-deploy-code-only) has its own gate.

## Hybrid mode (this machine, Cloudflare backends)

Set `APP_MODE=hybrid` and the `CLOUDFLARE_*` variables in `.env`, then `uv run uvicorn de_assistant.api.main:app`.
Queries embed through Workers AI and read Vectorize and D1 over the REST API, so torch is never loaded.
Add `LLM_PROVIDER=cloudflare` to answer with Workers AI too, or keep `ollama` / `openai` for the answer.

### Demo model picker and access

The default Cloudflare model uses the Workers AI binding; no provider API key
is entered in the browser. Access requires the owner login above.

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
