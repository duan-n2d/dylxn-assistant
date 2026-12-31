# Local presented-evidence accounting and optional strict grounding experiment

Scope: local/hybrid Python RAGService.ask and authenticated FastAPI /ask.
The Worker has a separate citation path. Neither path switches providers on failure.
These are source-accounting improvements and experimental quote checks, not a real model
accuracy result or general semantic verification. Review before release.

Reproduced at PR #3 commit 999341f: context packed a truncated section without excluding the
remaining retrieved sources; separators were not budgeted; the service returned arbitrary
nonempty answers and every retrieved source. Synthetic tests showed a hidden clipped fact,
wrong citations, exact but irrelevant quotations, statements omitting requested information
and unknown project configuration returned as successful HTTP 200 answers.

## Default (GROUNDING_MODE=citation)

- Pack complete line/sentence prefixes with actual remaining character budget, including source
  labels and separators. Returned/presented excerpts preserve original chunk IDs. The simple
  boundary heuristic does not establish grammatical completeness or recover upstream clipping.
- Preserve model prose, including paraphrase and synthesis. All recognized Source-like markers
  must be valid and refer to actual presented excerpts; missing/invalid/omitted source marker
  means abstain. Return only cited presented sources, compacting citation numbers to match their
  response positions. No provider call when no excerpt fits. Model/retrieval failures and empty
  output remain HTTP 503, with no provider fallback.
- Valid citation accounting is NOT evidence support: the default can still cite a visible
  excerpt for an unrelated or incorrect claim, including claims beyond its presented text.
  No semantic correctness, real hallucination rate, or release accuracy is established.

## Optional strict extractive mode (GROUNDING_MODE=strict)

- Deliberately narrow experimental mode: direct literal definitions/facts in English or
  Vietnamese, not a replacement for general RAG. Copy a complete presented sentence/line
  (whitespace only normalization) with one explicit source number. Never treat metadata alone
  as evidence. All nonempty output lines must match the exact cited excerpt.
- Direct literal subject/relation matching includes negative or non-answer predicates when
  checking ambiguity; nonidentical direct candidate predicates cause refusal rather than guessing.
  Do not accept incomplete scalar duration without units or explicit numeric alternatives.
  Obvious lexical corrective/false-example cues anywhere in presented evidence cause refusal.
- User-specific and compound questions, unsupported prose, malformed citations and insufficient
  direct evidence abstain. Identical literal facts from multiple sources keep the citations
  consistent with returned source order.

Strict mode will reject valid paraphrases, translations, comparisons, explanations, multi-hop
synthesis, and sometimes compatible differently expressed definitions. Its question, numeric
field and corrective-cue checks are narrow heuristics, not NLI or general negation detection.
It cannot validate source truth, currency, scope, upstream omitted content or arbitrary
surrounding corrections. The development mock response without citations abstains in both
modes. No model compliance, precision, recall, bilingual generalization or production quality
is established. Keep strict opt-in; evaluate coverage/quality independently before release.

Regression: uv run --no-sync pytest -q tests/test_grounding.py tests/test_context.py
tests/test_api_failures.py in a locked offline environment. Synthetic text, stub retrieval/LLM
and authenticated in-process HTTP; no external API/model use. The current scripts/eval_answers.py calls
RAGService with an Ollama adapter and judges only returned excerpts in citation order.
The evaluator records the mode and excludes clipped answers and malformed verdicts from
support counts. Historical raw-generation results predate these checks. Both evaluation
commands require a local index matching the readable corpus. Rebuild before testing strict
mode so hard-split sections are marked and excluded. No live quality claim follows from
these synthetic tests.
