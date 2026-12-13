# Official-docs fallback
Opt-in for deployments via `WEB_DOCS=1` (enabled automatically for signed-in
users of the isolated demo). A healthy empty retrieval or the local generator's
explicit `INSUFFICIENT` is eligible. Backend errors and malformed model responses
do not initiate search. The branch is independent of GraphRAG and never updates
the curated Vectorize/D1 release pointer.

Candidate URLs are selected from the checked-in official docs catalog. Run
`python3 ops/refresh-web-catalog.py` to refresh. This is **not** an unrestricted
web search or a model browser. The app never sends the question to a docs website;
it fetches at most three fixed HTTPS URLs without following redirects, limits
response sizes, extracts article paragraphs and asks the existing reranker and
selected model to answer using that evidence. Each output must pass the citation
format and bounds check; this is not an independent verifier of every claim.

Cited docs passages that pass the relevance and answer gates enter a separate
D1 `web_evidence` layer (one excerpt per URL), not the curated graph. It stores
no user question or model text. On later misses matching evidence is reused and
re-ranked. A saved excerpt is fresh for seven days; old rows are bypassed and
replaced when fresh evidence is cited. Search is not a new subscription and
still consumes Workers and model quotas. `WEB_DOCS=0` disables lookup and reuse.

Live QA: curated OLTP avoids web; check Airflow deferrable operator (source and
cache repeat), SQL Server clustered indexes (correct first-party source),
“Cluster Custer là gì” (clarifies rather than adding a claim), and an off-topic
question. The GraphRAG checkbox should not affect this fallback.

Observed on the demo (2026-12-13): Airflow definition fetched and cited
the official deferring page, saved one excerpt, and cited it from cache when
asked again. SQL Server clustered-index definition also saved one excerpt and
reused it. A differently phrased SQL Server question surfaced the official
reference but did not pass the answer citation gate; it added nothing. The
ambiguous spelling returned a clarification hint with zero writes. OLTP
answered from the existing release without a web stage.

Short overview queries for declared projects use a vetted introductory page and
section rather than requiring English terms in the question. On demo, “Kafka
gồm?” answered from Apache Kafka's introduction, saved the excerpt, and reused it
on an identical repeat. “Kafka gồm những gì?” found evidence but one model
response failed the citation gate; the runtime did not save an invalid answer.

## Structured evidence contract
`WEB_EVIDENCE_CONTRACT=1` is the isolated demo's opt-in deploy setting for the
web answer lane. The app assigns IDs to bounded passages before inference,
requires valid passage IDs in one structured JSON response, then rebuilds
display citations and compacts the cited sources. The model never transcribes quotes.
Only successfully cited passages are eligible for web cache writes. If the
contract fails after a credible source match, the app can show a reference
without exposing the rejected model text or writing evidence to the cache.
Checking that a passage was sent to the model is not an independent check
that it entails the claim. Curated answers, GraphRAG routing, and release activation are
unchanged. A rollback can set `WEB_EVIDENCE_CONTRACT=0` without a schema change.

Live spot-check of the passage-ID contract (2026-12-13): “Kafka gồm những gì?”,
SQL Server clustered-index count, and Airflow Deferrable Operators answered with
cited cached passages. Airflow TaskFlow answered from its official tutorial and
saved one new passage. An ambiguous term still returned no sources, and the
Graph Engineer curated definition did not enter the web lane.

## Runtime review: deadline and semantic support
- The ask trace shares a ~42 s wall-clock budget. Slow stages cannot each reset
  it; abortable HTTP calls receive an abort signal. Workers AI and D1 do not
  necessarily cancel an in-flight action when a response times out.
- Clef 2 rehearsal (2026-12-13): an authored Vietnamese-claim/English-evidence
  set, split 8 calibration / 8 holdout, gave 8/8 accepted true claims and 0/8
  accepted negatives at the preset .80 threshold. Lowest positive .9615,
  highest negative .1342. Batches of four took 162–296 ms and used 750–786 input
  tokens. This small test does not calibrate a probability of correctness.
- Enabled only for structured web responses on the separate demo
  (`WEB_VERIFY_CLAIMS=1`). The judge sees each claim and only its selected
  evidence, in one bounded call. Low/missing/invalid verdicts or judge failure
  return reference-only and skip writes; never auto-retry the judge.
- Live smoke: Kafka, SQL Server and Airflow positive cases passed. The false
  SQL Server premise was not accepted; it initially produced an unhelpful
  insufficient response. Judge stage was 213–332 ms; web generation was still
  the largest variable (1.17–5.02 s). Curated answers don't invoke this judge.
- The local-only evaluation worker accepts fixed cases. A temporary authenticated
  binding-probe route used for live QA was removed before enabling verification.

Round 4: model now corrects a premise only if the cited source explicitly
contradicts it. The SQL Server false premise was corrected and passed the
judge. A false TaskFlow version initially never reached generation: the
ranking model did not keep the correct official documentation. A request for
the exact release date remained unanswered.

Round 5: metadata questions rank a neutral subject/version lookup instead
of using the guessed version as a retrieval constraint. The raw question is
unchanged for generation. The TaskFlow false-premise case now surfaced its
official tutorial but one generation failed the response-format check; the
reference-only outcome persisted without a write. Ambiguous terms and the
unavailable exact date were still not guessed.

Round 6: API-native JSON is enabled only for the demonstrated Cloudflare Gemma
model on the web branch, with the same local validator and semantic gate.
On demo the TaskFlow false premise was corrected to Airflow 2.0, and Kafka,
SQL Server and Deferrable Operators remained grounded. Four calls were
2.11–3.40 s end-to-end; not evidence of a percentile or a speedup.

Round 7: an opt-in comparison turned off thinking for curated Gemma only.
SCD fast answered with correct source in 4.37 s; the standard result was not
captured rather than claiming a win. OLTP fast lost citation (1.86 s vs
standard 5.10 s supported), and Hybrid fast refused (1.43 s vs standard
15.19 s answering from a secondary chapter). Do not promote the fast mode.

Round 8: D1 confirmed that the Hybrid Search chapter existed and led the
literal lexical retrieval; the later selection had dropped it. A
version-pinned, exact title-and-scope definition can now be extracted from
its explicit lead paragraph before inference. It does not cross scopes or
treat a mention as a definition. Hybrid took 47–59 ms on the demo and cited
the primary chapter, vs 15.19 s and a secondary source previously. The
default live answer rubric passed 9/9 on the same release; remaining
generated curated answers took 9.53–19.00 s for the positive cases.

Round 9: the opt-in curated fast path now uses evidence IDs, native JSON
and the same judge, not legacy inline citations. ETL (2.54 s), OLTP
(2.70 s), and Mộc-17 (1.41 s) passed; the missing batch approver was still
refused. SCD Type 2 did not pass verification (2.93 s, reference-only),
and mixed Type 1/2/3 material was in the input. Standard remains the
default; no slower retries are hidden within the fast trial.

Round 10: for a single explicitly named variant, the fast branch can
prioritize the matching section and exclude contradictory siblings from
the same document family. SCD Type 2 passed in 2.71 s and OLTP in 2.83 s.
A Type 2 vs Type 1 comparison intentionally was not filtered, but failed
the semantic gate in fast mode; it should use the standard path instead.

Round 11: explicit multiple variants go to standard even in the fast
trial. A single Type 2 request passed (1.24 s); Type 2 vs Type 1 got the
standard route as intended, but still ended reference-only after 23.22 s.

Round 12: an exact two-variant comparison now quotes both explicit
introductory paragraphs from one pinned chapter when both are available.
Extra constraints and ambiguous or missing sections still go through the
normal path. SCD Type 2 vs Type 1 showed both primary sources without a
generator, 236–464 ms including retrieval (final 362 ms), versus the prior
23.22 s reference-only response. Hybrid and web TaskFlow still passed live
smoke after the contrast change. Fast generation remains opt-in; cannot
infer a tail latency or semantic guarantee from this corpus.
