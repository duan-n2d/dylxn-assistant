# Answer-quality QA for the Dylxn demo

This suite tests **answers returned to the browser**, not just ranking.
The nine Vietnamese cases in `answer-cases-vi.json` cover six answers
(Graph Engineer, SCD Type 2, ETL/ELT, hybrid search, OLTP, bilingual
Mộc‑17) and three refusals (two related-but-unsupported, one unrelated).

## Checklist

- [ ] Run the authored regression corpus: `node cloudflare/eval/check-answer-quality.mjs`.
- [ ] Run failure-injection tests: `node --test cloudflare/tests/answer-quality.mjs`.
- [ ] After QA deployment, capture every canonical question's actual HTTP
  status and parsed `/ask` response from the intended demo and release.
  Verify which deployment is serving; do not substitute an authored answer.
- [ ] Run the complete gate:
  `node cloudflare/eval/check-answer-quality.mjs --results /tmp/answer-capture.json --release <active-release>`.
  Check that the report has nine cases, no failures and no "NOT RUN".
- [ ] Manually spot-check one supported answer against its cited excerpt
  and one related-but-unsupported answer. Record any factual error outside
  the automated pattern checks. Do not save credentials, cookies or auth
  links in a capture.

Capture format (include all nine known IDs once):

```json
{
  "cases": [
    {
      "id": "graph-engineer",
      "status": 200,
      "body": {
        "answer": "The actual answer as returned, including its cite marker",
        "grounded": true,
        "knowledgeRelease": "The observed release",
        "sources": [{"title":"Observed source title","source":"Observed source path"}]
      }
    }
  ]
}
```

Raw/API-compatible capture requires the source path and exact section title.
The evaluator also recognizes the UI's Vietnamese citation markers. Use
`--ui-results` only if a UI-only capture cannot include the source paths;
that is a weaker title-only evidence check. Use `--allow-partial` only to
iterate/debug; it cannot count as complete QA. Tests with no `--results`
label themselves as synthetic, not a live test.

## Strengths and limits

Required facts must appear near an inline citation to the expected source
section. Known wrong facts and malformed/out-of-range cites fail. For
unanswerable questions the API must explicitly refuse without citing or
appending a speculative answer; upstream/unverified errors do not count.
Source arrays can include consulted, unused candidates, which are not cited
evidence. This is deterministic coverage of a few known assertions, not proof
that every sentence is entailed or that every issue is covered. Variants with
unexpected phrasing may need manual review rather than weaker rules.
