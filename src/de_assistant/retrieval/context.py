import re
from dataclasses import dataclass, replace

from de_assistant.config import settings
from de_assistant.retrieval.retriever import RetrievedChunk


@dataclass
class Context:
    text: str
    # Only sources whose body was actually presented; content is the exact excerpt.
    # Position + 1 is the citation number in text. Original chunk identity is retained.
    sources: list[RetrievedChunk]


# A conservative boundary at sentence punctuation followed by whitespace, or a newline.
# This is not a general sentence segmenter; never include a partial final unit.
_BOUNDARY = re.compile(r"(?<=[.!?])(?=\s)|(?=\r?\n)")


def evidence_units(text: str) -> list[str]:
    """Complete lines/sentences, normalizing only layout whitespace for quote matching."""
    return [
        " ".join(unit.split())
        for unit in re.split(r"\r?\n+|(?<=[.!?])\s+", text.strip())
        if unit.strip()
    ]


def _prefix(content: str, limit: int) -> str:
    content = content.strip()
    if limit <= 0:
        return ""
    if len(content) <= limit:
        return content
    # Do not allow the truncated end of a sentence to become evidence.
    end = max((m.start() for m in _BOUNDARY.finditer(content) if m.start() <= limit), default=0)
    return content[:end].rstrip()


def build_context(chunks: list[RetrievedChunk]) -> Context:
    """Pack citation-numbered excerpts with an exact character budget, including separators."""
    sections: list[str] = []
    presented: list[RetrievedChunk] = []
    remaining = settings.context_max_chars

    for chunk in chunks:
        if remaining <= 0:
            break
        index = len(presented) + 1
        # Source metadata is not evidential text and is rendered on single lines.
        header = (
            f"[Source {index}]\n"
            f"Title: {' '.join(chunk.title.split())}\n"
            f"Section: {' '.join((chunk.heading or 'Root').split())}\n"
            f"Source: {' '.join(chunk.source.split())}\n\n"
        )
        separator = "\n\n" if sections else ""
        excerpt = _prefix(chunk.content, remaining - len(separator) - len(header))
        if not excerpt:
            continue
        section = separator + header + excerpt
        sections.append(section)
        remaining -= len(section)
        presented.append(replace(chunk, content=excerpt))

    return Context(text="".join(sections), sources=presented)
