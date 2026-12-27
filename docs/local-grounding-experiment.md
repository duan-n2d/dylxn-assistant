# Local extractive grounding experiment (draft-only)

Scope: local/hybrid Python RAGService.ask and the authenticated FastAPI /ask route.
The Cloudflare Worker, model providers, retrieval algorithms, and provider fallback are unchanged.
This is NOT a general answer-accuracy improvement or release recommendation.

Reproduced at PR #3 commit 999341f: context packed a truncated section without excluding the
remaining retrieved sources; separators were not budgeted; the service returned arbitrary
nonempty answers and every retrieved source. Synthetic tests showed a hidden clipped fact,
wrong citations, exact but irrelevant quotations, statements omitting requested information and
unknown project configuration returned as successful HTTP 200 answers.

Experimental policy:
- Context packs only complete line/sentence prefixes that fit the character budget, including
  labels and separators. Sources are only the exact presented excerpts, preserving chunk IDs.
  The boundary heuristic is intentionally simple and does not recover upstream truncation or
  establish grammatical/semantic completeness in arbitrary Markdown, abbreviations or languages.
- Each output line must quote a complete presented line/sentence (whitespace normalization
  only), cite the specific excerpt, and directly define the literal topic of a simple
  English or Vietnamese definition/direct-field question. Metadata alone is not evidence.
- A simple numeric field requires a leading numeric value; duration must include a unit.
  User-specific and compound questions, ambiguous differently worded direct statements,
  incorrect/missing citations, unsupported model prose, and insufficient evidence abstain.
  Successful responses compact citation numbers to the returned source list, retaining
  identifiers internally. A failure of retrieval or the configured model remains HTTP 503;
  no provider fallback. Empty model output remains an error. No presented excerpt returns
  a successful abstention without a provider call.

This strict mode is intentionally incomplete: it will reject valid paraphrases, translations,
comparisons, explanations, multi-hop synthesis, and even compatible differently expressed
definitions. Its relevance and field-shape checks are narrow heuristics, not natural-language
entailment. It cannot validate whether a source is true, current, correctly scoped, or whether
its surrounding context negates the quoted statement. It does not establish model compliance,
precision, recall, bilingual generalization, production accuracy or real hallucination rates.
The development mock response abstains because it is not evidence. The implementation is for
draft review only, not merge/deploy as a broad RAG answer replacement.

Regression: run uv run --no-sync pytest -q tests/test_grounding.py tests/test_context.py
tests/test_api_failures.py in a locked offline environment. Fixtures use synthetic text,
stub retrieval/LLM, and authenticated in-process HTTP, without external API/model use.
The earlier scripts/eval_answers.py directly invokes an Ollama model, not this authenticated
route; it is not validation of this gate. No external model or legacy benchmark was run.
