# Dylxn graph expansion trial

This is a small D1 relation overlay, not a new graph database. The default
path remains D1 FTS + Vectorize. A signed-in user can opt in on an individual
question. Only a relationship-style question with both endpoints of a known
edge can add evidence. The code never follows a second hop, never discards
baseline candidates to make room, and allows at most two added chunks from
one verified knowledge release. Graph evidence enters the existing reranker
and context budget; it is not itself a citation. An error or timeout falls back
to the existing retrieval path.

Operator preparation is separate from code deployment. The demo D1 needs
migration 0005. Run `python3 eval/prepare-demo-graph.py` to validate the
curated evidence anchors offline. With the isolated demo login, add
`--apply` to prepare and verify the overlay for the active knowledge
version. Release membership is enforced by the database and again on
read. The metadata revision is switched only after verifying the rows.
For a new knowledge release, prepare that release's overlay before using
the trial. No older graph revision is silently mixed into the new release.

## Comparison checklist

- Compare GraphRAG off/on for `dbt snapshot liên quan thế nào đến khóa thay thế?`
  and `natural key liên quan thế nào đến SCD Type 2?`; record sources,
  citations, and `Server-Timing` graph duration.
- Confirm `OLTP là gì?` does not use graph even when requested.
- Confirm unsupported endpoints do not expand results (e.g. a domain
  concept compared to an unrelated topic).
- Distinguish **added candidates**, **retained in model context**, and
  **cited in the final answer**. None of these counts alone proves answer quality.
- Keep GraphRAG opt-in until a larger evaluation shows a consistent benefit.
  Generated-answer timing can vary between trials even with identical sources.

## Recorded demo comparison

Live smoke on the current study release; this is a small comparison and not
a load test or a claim of answer-quality improvement:

| Question | Graph off | Graph on |
| --- | --- | --- |
| dbt snapshot and the Vietnamese alias for surrogate key | Explicit refusal | No new candidate; same refusal. Graph lookup: 19 ms. |
| natural key and SCD Type 2 | Answered with sources; some grouped citations were not rendered as links | Model hit its 38 s deadline; graph lookup was 35 ms. The UI did not preserve graph counts for this error response. |
| OLTP definition | Not paired for this control | Correct source; graph route not used. |
| dbt snapshot and sleep | Not paired for this control | No matching edge, no graph sources, explicit refusal. |

Local QA: 37 Node tests, 10 Python publisher tests, 24/24 cached retrieval cases,
and 13 evidence-backed overlay edges validated against the live knowledge release.
The local integration test confirms that a genuinely missing graph candidate can
be added, reranked, and cited as context without mixing releases; neither live
pair demonstrated an answer improvement.

Keep the trial opt-in. Next review: map matched aliases to canonical concepts
before ranking, evaluate across more cross-document questions, and fix grouped
citation rendering separately. Do not treat one model timeout as graph latency.
