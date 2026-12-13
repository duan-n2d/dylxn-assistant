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
