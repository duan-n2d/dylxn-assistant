from dataclasses import dataclass

from de_assistant.ingestion.models import Document


@dataclass
class Chunk:
    id: str
    source: str
    title: str
    heading: str | None
    content: str
    metadata: dict[str, object]


DEFAULT_MAX_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 200


def _split_text(
    text: str,
    max_chars: int,
    overlap_chars: int,
) -> list[str]:
    """
    Split long text while trying to preserve paragraph boundaries.
    """
    if len(text) <= max_chars:
        return [text.strip()]

    paragraphs = text.split("\n\n")

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        paragraph = paragraph.strip()

        if not paragraph:
            continue

        candidate = paragraph if not current else f"{current}\n\n{paragraph}"

        if len(candidate) <= max_chars:
            current = candidate
            continue

        if current:
            chunks.append(current.strip())

        # Very large individual blocks need a hard split.
        if len(paragraph) > max_chars:
            start = 0

            while start < len(paragraph):
                end = min(start + max_chars, len(paragraph))
                chunks.append(paragraph[start:end].strip())

                if end >= len(paragraph):
                    break

                start = max(end - overlap_chars, start + 1)

            current = ""
        else:
            current = paragraph

    if current:
        chunks.append(current.strip())

    return chunks


def chunk_documents(
    documents: list[Document],
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[Chunk]:
    """
    Convert parsed Documents into retrieval-friendly chunks.
    """
    if max_chars <= 0 or not 0 <= overlap_chars < max_chars:
        raise ValueError("Chunk size must be positive and greater than overlap.")
    chunks: list[Chunk] = []
    # A file can repeat a heading (e.g. several "Grain" subsections). Without a
    # suffix those sections share a chunk id and overwrite each other in Qdrant.
    seen_sections: dict[tuple[str, str], int] = {}
    used_sections: set[tuple[str, str]] = set()

    for document in documents:
        pieces = _split_text(
            document.content,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )

        name = section = document.heading or "root"
        occurrence = seen_sections.get((document.source, name), 0) + 1
        if occurrence > 1:
            section = f"{name}#{occurrence}"
        # A real heading can already be called "Grain#2".
        while (document.source, section) in used_sections:
            occurrence += 1
            section = f"{name}#{occurrence}"
        seen_sections[(document.source, name)] = occurrence
        used_sections.add((document.source, section))

        hard_split = any(len(block.strip()) > max_chars for block in document.content.split("\n\n"))
        for index, content in enumerate(pieces):
            chunk_id = f"{document.source}:{section}:{index}"

            metadata = {
                **document.metadata,
                "source": document.source,
                "title": document.title,
                "heading": document.heading,
                "chunk_index": index,
            }

            if hard_split:
                metadata["hard_split"] = True
            chunks.append(
                Chunk(
                    id=chunk_id,
                    source=document.source,
                    title=document.title,
                    heading=document.heading,
                    content=content,
                    metadata=metadata,
                )
            )

    return chunks
