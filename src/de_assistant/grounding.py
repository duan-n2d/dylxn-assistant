"""Fail-closed extractive grounding prototype.

This deliberately supports only literal definition/direct-field questions, not semantic
entailment, translated paraphrases or synthesis. Source content may itself be inaccurate.
"""

import re

from de_assistant.retrieval.context import Context, evidence_units
from de_assistant.retrieval.retriever import RetrievedChunk

_CITATION_LINE = re.compile(r"(.+?)\s+\[Source ([1-9][0-9]{0,2})\]")
_CITATION_MARKER = re.compile(r"\[\s*source\b", re.IGNORECASE)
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
    r"không rõ|không biết|không xác định|tùy|phụ thuộc|có thể cấu hình)\b",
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


def _direct_match(focus: str, quote: str) -> bool:
    if _CITATION_MARKER.search(quote) or _USER_SPECIFIC.search(quote):
        return False
    # Require the exact subject to be directly defined, not a mere keyword overlap.
    match = re.fullmatch(
        rf"(?:(?:a|an|the) )?{re.escape(focus)}\s+{_RELATION}\s+(.+)",
        quote,
        re.IGNORECASE,
    )
    if not match:
        return False
    predicate = match.group(1).strip(" .!?")
    if not predicate or _NONANSWER.search(predicate):
        return False
    if _DURATION_FIELD.search(focus) and not _DURATION_VALUE.search(predicate):
        return False
    if _NUMERIC_FIELD.search(focus) and not re.match(r"\d", predicate):
        return False
    return bool(re.search(r"\w", predicate))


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
    # Refuse ambiguous/contradictory direct statements. Without a semantic verifier,
    # we cannot safely choose between differently worded candidate values.
    direct_units = {
        unit.casefold().rstrip(".!?")
        for source in context.sources
        for unit in evidence_units(source.content)
        if _direct_match(focus, unit)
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
