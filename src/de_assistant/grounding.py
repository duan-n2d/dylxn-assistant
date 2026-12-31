"""Fail-closed extractive grounding prototype.

This deliberately supports only literal definition/direct-field questions, not semantic
entailment, translated paraphrases or synthesis. Source content may itself be inaccurate.
"""

import re

from de_assistant.retrieval.context import Context, evidence_units
from de_assistant.retrieval.retriever import RetrievedChunk

_CITATION_LINE = re.compile(r"(.+?)\s+\[Source ([1-9][0-9]{0,2})\]")
_CITATION_MARKER = re.compile(r"\[\s*(?:sources?|nguồn)(?=\b|\d)", re.IGNORECASE)
_CITATION = re.compile(r"\[Source ([1-9][0-9]{0,2})\]")
_EN_QUESTION = re.compile(r"(?:what (?:is|are) (?:the )?)(.+)", re.IGNORECASE)
_VI_QUESTION = re.compile(r"(.+?) là gì", re.IGNORECASE)
_USER_SPECIFIC = re.compile(
    r"\b(?:my|our|your|this|actual|current|mine|ours|tôi|mình|bạn|chúng ta|của tôi|"
    r"dự án này|hiện tại|thực tế)\b",
    re.IGNORECASE,
)
# Only simple explicit subject phrases; reject compound/conditional questions.
_COMPLEX = re.compile(
    r"[?,;:!\n]|\b(?:and|or|if|versus|vs|why|how|when|where|và|hay|hoặc|nếu|tại sao)\b",
    re.IGNORECASE,
)
_NONANSWER = re.compile(
    r"\b(?:configurable|unknown|unspecified|depends|varies|not|none specified|"
    r"không|tùy|phụ thuộc|có thể cấu hình)\b",
    re.IGNORECASE,
)
_NUMERIC_FIELD = re.compile(
    r"\b(?:duration|count|size|number|limit|capacity|age|timeout|latency|rate|"
    r"thời gian|số lượng|kích thước|giới hạn|dung lượng|độ trễ|tỷ lệ)\b",
    re.IGNORECASE,
)
_DURATION_FIELD = re.compile(r"\b(?:duration|timeout|latency|thời gian|độ trễ)\b", re.IGNORECASE)
_DURATION_VALUE = re.compile(
    r"^\d+(?:[.,]\d+)?\s*(?:ms|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|"
    r"years?|giây|phút|giờ|ngày|tuần|tháng|năm)\b",
    re.IGNORECASE,
)
# Reject explicit corrective/false-example cues in any presented evidence in strict mode.
# This heuristic is intentionally not a general contextual-negation detector.
_CORRECTIVE = re.compile(
    r"\b(?:wrong|false|incorrect|misleading|not true|counterexample|sai|không đúng|"
    r"không chính xác|ví dụ sai)\b",
    re.IGNORECASE,
)
_ALTERNATIVE = re.compile(r"\b(?:or|and|to|through|hoặc|hay|đến|và)\b|[–—]", re.IGNORECASE)
# Scope qualifiers require a literal single subject; not implicit project-specific facts.
_RELATION = r"(?:is|are|means|refers to|equals|là|có nghĩa là)"


def _focus(question: str) -> str | None:
    question = " ".join(question.strip().rstrip("?").split())
    match = _EN_QUESTION.fullmatch(question) or _VI_QUESTION.fullmatch(question)
    if not match:
        return None
    focus = match.group(1).strip()
    if not focus or _USER_SPECIFIC.search(focus) or _COMPLEX.search(focus):
        return None
    return focus


def _direct_predicate(focus: str, quote: str) -> str | None:
    """Literal subject/relation, including negative and non-answer predicates."""
    match = re.fullmatch(
        rf"(?:(?:a|an|the) )?{re.escape(focus)}\s+{_RELATION}\s+(.+)",
        quote,
        re.IGNORECASE,
    )
    return match.group(1).strip(" .!?") if match else None


def _direct_match(focus: str, quote: str) -> bool:
    if _CITATION_MARKER.search(quote) or _USER_SPECIFIC.search(quote):
        return False
    predicate = _direct_predicate(focus, quote)
    if not predicate or _NONANSWER.search(predicate) or _CORRECTIVE.search(predicate):
        return False
    if _DURATION_FIELD.search(focus) and not _DURATION_VALUE.fullmatch(predicate):
        return False
    if _NUMERIC_FIELD.search(focus) and (
        not re.match(r"\d", predicate) or _ALTERNATIVE.search(predicate)
    ):
        return False
    return bool(re.search(r"\w", predicate))


def citation_accounted_answer(
    answer: str, context: Context
) -> tuple[str, list[RetrievedChunk]] | None:
    """Validate citation syntax/visibility and map cited excerpts to returned source order.

    This is not a semantic claim checker: synthesis and paraphrases may still be unsupported.
    Every Source-like marker must be valid and refer to a presented excerpt. No marker,
    malformed marker, or omitted source means abstention. The answer prose is unchanged.
    """
    markers = list(_CITATION_MARKER.finditer(answer))
    if not markers or not re.search(r"\w", _CITATION.sub("", answer)):
        return None
    numbers: dict[int, int] = {}
    selected: list[RetrievedChunk] = []
    output: list[str] = []
    offset = 0
    for marker in markers:
        match = _CITATION.match(answer, marker.start())
        if match is None:
            return None
        index = int(match.group(1))
        if index > len(context.sources):
            return None
        if index not in numbers:
            selected.append(context.sources[index - 1])
            numbers[index] = len(selected)
        output.extend((answer[offset : match.start()], f"[Source {numbers[index]}]"))
        offset = match.end()
    output.append(answer[offset:])
    return "".join(output), selected


def grounded_answer(
    question: str, answer: str, context: Context
) -> tuple[str, list[RetrievedChunk]] | None:
    """Accept only direct extractive quotes from the specific cited, presented source.

    No unquoted prose is passed through. Each nonempty line must be one complete evidence
    unit and cite exactly one source. Compact final citations to the returned source order;
    preserve the source chunk identity and exact presented excerpt. Any invalid line rejects
    the whole answer rather than returning a misleading partial response.
    """
    focus = _focus(question)
    if focus is None:
        return None
    if any(
        _CORRECTIVE.search(source.content) or source.metadata.get("hard_split")
        for source in context.sources
    ):
        return None
    # Refuse ambiguous/contradictory direct statements. Without a semantic verifier,
    # we cannot safely choose between differently worded candidate values.
    direct_units = {
        _direct_predicate(focus, unit).casefold()
        for source in context.sources
        for unit in evidence_units(source.content)
        if _direct_predicate(focus, unit)
    }
    if len(direct_units) != 1:
        return None
    lines = answer.strip().splitlines()
    if not lines:
        return None
    selected: list[RetrievedChunk] = []
    numbers: dict[int, int] = {}
    rendered: list[str] = []
    for line in lines:
        match = _CITATION_LINE.fullmatch(line.strip())
        if not match:
            return None
        quote, index = " ".join(match.group(1).split()), int(match.group(2))
        if index > len(context.sources):
            return None
        source = context.sources[index - 1]
        if quote not in evidence_units(source.content) or not _direct_match(focus, quote):
            return None
        if index not in numbers:
            selected.append(source)
            numbers[index] = len(selected)
        rendered.append(f"{quote} [Source {numbers[index]}]")
    return "\n".join(rendered), selected
