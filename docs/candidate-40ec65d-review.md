# Candidate review · 31 December 2026

**NO-GO for merging the submitted PR or releasing to production.** The two local fixes
are ready for review and isolated CI. A passing local bundle cannot establish the
status of a remote build, deployment, Access policy, database or model.

| Revision | Commit |
|---|---|
| Main | `f35d763fa76718412a05d06bb73d448b00b4b564` |
| PR 2 | `9099e61c5105ad3618dc5735e928c1517f54f3c6` |
| PR 3 | `999341f403f1f39202813b87ab56839ce194d122` |
| PR 4 submitted | `40ec65daa832d35483d3991a8c86dc45cac7e656` |
| Local Worker fixes | `ce0ccf005d940f0ca36f264481c2cdb415f1059e` |
| Local Python fixes | `f54066cdfe6b600917ac801e8453ee252d8c28ae` |

## Findings and fixes

- **High, authentication.** The inherited [Worker routes](../cloudflare/src/index.ts)
  admitted a standalone bearer or a seven-day session obtained by invitation or pairing.
  Logout cleared a browser cookie without revoking the session. A PIN form alone would
  have left those paths open. [Owner middleware](../cloudflare/src/access.ts) now checks
  a signed, pinned owner Access assertion on every private request. A correctly configured
  four-digit PIN unlocks a single revocable session for at most 30 minutes. The reserved
  local value also requires explicit HTTPS loopback development mode. No default PIN.
  Exact origin and JSON are mandatory on POST. A single D1 row admits five submissions
  including successes, then requires an hour since the last admitted attempt. A synthetic
  burst of 12 produced five denials and seven throttles. No caller-selected limiter keys.
- **High, separate FastAPI service.** The [API](../src/de_assistant/api/auth.py) accepted
  requests when APP_TOKEN was absent. It now requires a private machine credential of
  at least 32 printable ASCII characters and omits chained provider exceptions from logs.
  Keep this separate API on loopback. It does not implement the browser PIN protocol.
- **High, inconsistent evidence.** [Index sync](../src/de_assistant/retrieval/indexer.py)
  changed Qdrant in batches before committing SQLite. Interruption could expose deleted or
  mixed versions, and a subsequent parse failure could promote a partial file. A durable
  SQLite marker now blocks local retrieval until repair. Failed files use committed data.
  Invalid first batches are rejected before collection replacement. The existing empty
  corpus rule still preserves the old index, including after deleting the last source.
  This is neither transactional rollback across stores nor secure erasure.
- **Medium, grounding and evaluation.** Provider truncation, mixed malformed citations
  and hard-split fragments could be accepted. The old [answer evaluator](../scripts/eval_answers.py)
  skipped RAGService and treated nonempty strings such as JSON "false" as true. It now
  runs the actual gate, judges only cited evidence and rejects malformed or truncated
  verdicts. Both Python evaluations verify current payloads in both local stores before
  scoring. Worker citations are compacted, and degraded refusals fail grading.
  Standard citation checks still allow unrelated prose. Require independent evidence
  before interpreting a grounded flag as factual verification. Strict extraction remains
  a narrow opt-in heuristic. Rebuild local indexes to mark hard splits.
- **Medium, ingestion.** Excluded linked files and local junctions. Reject Markdown
  frontmatter aliases and oversized CSV rows or expansions instead of indexing
  unlabeled fragments. Use a trusted input directory. Existing bad files may retain
  their last successful text.
- **Medium, preview build.** No Worker or workflow diff from main through PR 4 and
  no redacted hosted failure log in the checkout. Both original configs bundled.
  In cloudflare/ the local command `npm run build` returned
  `npm error Missing script: "build"`. The new script typechecks and performs
  a dry run with placeholder IDs. The remote root, command, failing phase and cause
  remain unknown. A separate upload command could still target the legacy Worker.
  See [release controls](../cloudflare/ops/RELEASES.md).

## Local evidence

Windows, Node 24.23.0, Wrangler 4.169.0, Python 3.12.7. Tests used an isolated
environment and working directory, synthetic data, in-memory SQLite D1 substitutes,
temporary Qdrant/FTS stores, signed test identities and stub models. Python used
a minimal test environment with the source tree on PYTHONPATH. No full model stack
or locked Python environment was validated. The baseline had 197 Python and 61
Node passes. The fixed tree had 221 Python, 66 Node and 10 Worker Python passes.
Two model downloads were skipped and two repository-corpus tests were deselected.
One Starlette test-client deprecation warning remained. No real model, live holdout,
browser device, deployment or production resources were exercised.

Commands below assume an isolated home, temp and package configuration, a fresh
credential-free checkout and a local test virtual environment. The Node test preload
used for the review blocked fetch and socket connections. The candidate used
`npm ci --offline --ignore-scripts --no-audit --no-fund`. The fix added jose 6.3.1
from the official npm registry and checked lock consistency by dry run.

```powershell
$root = (Get-Location).Path
$local = Join-Path $root '.cache'
$env:PYTHONPATH = "$root\src"
$env:PATH = "$root\.venv\Scripts;$env:PATH"
$env:HF_HUB_OFFLINE = "1"
$env:PYTHONUTF8 = "1"
$env:WRANGLER_SEND_METRICS = "false"
ruff check src tests scripts
ruff format --check src tests scripts
Set-Location $local
python -m pytest -q ..\tests -k "not test_golden_set_matches_knowledge_base and not test_knowledge_base_chunk_ids_are_unique" --tb=short
Set-Location "$root\cloudflare"
npm.cmd ci --dry-run --offline --ignore-scripts --no-audit --no-fund
npm.cmd run build
node ops/demo-config.mjs test
foreach ($config in 'wrangler.demo.example.json','wrangler.jsonc') {
  node node_modules/wrangler/bin/wrangler.js deploy --dry-run --config $config --outdir "$local\$config-build"
}
$env:DYLXN_TEST_BUNDLE = "$local\wrangler.demo.example.json-build\index.js"
Set-Content "$local\offline.cjs" "globalThis.fetch=async()=>{throw Error('offline')}; require('net').Socket.prototype.connect=function(){throw Error('offline')}" -Encoding ascii
node --require "$local\offline.cjs" --test tests/*.mjs
python -m unittest discover -s tests -p 'test_*.py'
node eval/measure-retrieval.mjs
node eval/check-answer-quality.mjs
node eval/check-holdout.mjs
```

Cached retrieval matched 24/24 source sets. Authored answers passed 9/9. Only the
eight holdout definitions were validated. No live score was obtained. The graph
preparation step reads the repository corpus and was excluded with the two corpus tests.

## Release blockers

For the 27 December build failure, see the
[Workers Builds instructions](../cloudflare/ops/RELEASES.md#workers-builds-for-branch-previews).
Require the hosted branch check and clean CI on the amended SHA.
Before any production approval, validate [Access and secret configuration](../cloudflare/README.md#owner-login),
key rotation, migration 0007 and a verified knowledge release on a separate staging target.
Check actual browser cookies, redirects, logout, throttling and expiry there. Run an
authorized live quality evaluation with known cost and provenance. No external changes
were made during this review.
