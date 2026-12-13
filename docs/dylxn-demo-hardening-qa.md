# Dylxn demo hardening: QA checklist

Scope: the isolated demo only. Do not change the original Worker, Learning OS,
shared Cloudflare settings, auth secrets, DNS, or the GitHub default branch.

## Before deployment

- [x] Review the source snapshot and reproduce the QA from a clean demo-branch checkout.
- [x] Verify the pinned Worker, account ID, D1 ID and Vectorize index with
  `cd cloudflare && node ops/demo-config.mjs verify wrangler.demo.json`.
- [x] Confirm the remote default branch was left unchanged. The proposed legacy workflow is plan-only on the demo branch.
- [x] Run `bash cloudflare/ops/qa-demo.sh`: TypeScript, anonymous Wrangler bundle,
  the Node and Python suites, retrieval replay and labeled answer fixtures.
- [x] When testing the original local stack as well, run its Python suite. Its
  two model-download tests are optional by default; report them as skipped if not run.
- [x] Backfill the active isolated FTS5 table and verify the full text manifest
  and vector IDs. A staging release cannot be activated without both checks.
- [x] BM25 changes in a different release must not reorder this release.
- [x] One bad retrieval branch may still produce a grounded answer when enough
  evidence remains. No evidence during a partial outage returns an availability
  error, not a statement that the knowledge base contains no answer.
- [x] Logs and timing headers contain only stage, durations, status, release,
  provider, request ID and source count. No question, source text or credentials.

## Deployment and live QA

- [x] Record the previous Worker version; deploy **code only** to the pinned demo.
- [x] Check the active Worker version and knowledge release differ only where
  intended. The publication and activation of knowledge are separate actions.
- [x] With an existing signed-in session, run all nine study cases in
  `cloudflare/eval/answer-cases-vi.json`. Compare facts, refusal behavior and
  citation targets with `eval/check-answer-quality.mjs --results <json> --release <id>`.
  Authored fixtures alone are not live evidence. Execution is complete; the separate pass gate below is not green.
- [ ] On real Android, check sign-in, source links, and the model selector.
- [ ] External providers: mock coverage first; only run a real key test if
  a provider key and its usage have been authorized.
- [ ] If a live regression appears, keep the last good Worker or fix and
  re-run the relevant checks. A code rollback must not change the D1 pointer.
  Knowledge rollback selects a prior verified snapshot if there is one.


## Recorded results

* [x] Node: 33 tests; release-control Python: 10 tests; original Python stack:
  42 passed and 2 optional model-download cases skipped; Ruff lint and format passed.
* [x] Frozen retrieval replay: 24/24. Authored answer fixture: 9/9.
* [x] D1 isolated table and Vectorize verified for all 36 chunks of the active release.
* [x] Recovery simulations: keyword-only; vector-only; partial-outage failure;
  invalid release; staging does not shift BM25 of the active release.
* [x] Live smoke on the demo, answer UI and exact source paths: 9/9 cases **run**.
* [ ] Strict live answer quality gate: **8/9 pass**. Hybrid Search cited the related
  GraphRAG chapter instead of the primary Hybrid Search section; the rubric
  intentionally continues to fail that case. One earlier SCD request reached
  the generation deadline; a later complete run had a valid cited answer.
* [ ] Native Android device and real paid-provider keys: not tested. No default
  GitHub branch merge, configured CI deploy secrets, or production promotion.
* [ ] GitHub push: no authenticated GitHub CLI/credential path was verified.
  The verified local branch is included in the Git bundle.

## Flow review and measured performance

Actual Worker `Server-Timing`; this is a small sample, not a load test or p95.

| Flow | End-to-end Worker | Generation |
| --- | ---: | ---: |
| Verified definition read | 122 ms | None |
| No relevant evidence | 527 ms | None |
| Grounded ETL/ELT | 8.102 s | 7.635 s |
| Grounded SCD Type 2 | 20.728 s | 20.110 s |
| Hybrid with wrong-primary-source citation | 15.212 s | 14.613 s |

Do not rewrite the Worker in Rust based on these measurements: the sampled
generative paths spent roughly 94–97% waiting for the model. First measure
timeout and generation quality by route, and benchmark a request-wide model
and context budget rather than adding exceptions for specific questions.

Review the contract as a pipeline: release selection, normalized query, two
independent lookup branches, source ranking, answer or refusal, and citation
validation. Curated exact definitions are a separate intentional product route,
not a patch for failed benchmark questions. The bilingual alias remains a small
static rule; if it grows, put it in the versioned dictionary with corpus-level
tests. The next quality improvement should prioritize section-title and
primary-source evidence across the entire corpus, then re-run the source sets
and answer-quality gates on new questions.
