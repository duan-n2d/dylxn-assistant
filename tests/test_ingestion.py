from pathlib import Path

import pytest

from de_assistant.ingestion.chunker import chunk_documents
from de_assistant.ingestion.loader import load_markdown_files
from de_assistant.ingestion.models import Document
from de_assistant.ingestion.parser import parse_frontmatter, parse_markdown


def test_load_markdown_files(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# A")
    (tmp_path / "b.md").write_text("# B")
    (tmp_path / "ignore.txt").write_text("ignore")

    files = load_markdown_files(tmp_path)

    assert len(files) == 2


def test_parse_frontmatter() -> None:
    text = """---
title: Test Document
type: tutorial
tags:
  - dbt
  - modeling
---

# Hello

Content.
"""

    metadata, body = parse_frontmatter(text)

    assert metadata["title"] == "Test Document"
    assert metadata["type"] == "tutorial"
    assert metadata["tags"] == ["dbt", "modeling"]
    assert "# Hello" in body


def test_parse_markdown(tmp_path: Path) -> None:
    path = tmp_path / "test.md"

    path.write_text(
        """# Data Modeling

Introduction.

## Fact Tables

Fact table content.

## Dimensions

Dimension content.
""",
        encoding="utf-8",
    )

    documents = parse_markdown(path)

    assert len(documents) == 3
    assert documents[0].heading == "Data Modeling"
    assert documents[1].heading == "Fact Tables"
    assert documents[2].heading == "Dimensions"


def test_chunk_documents() -> None:
    document = Document(
        source="test.md",
        title="Test",
        heading="Section",
        content="A " * 2000,
        metadata={"domain": "data-engineering"},
    )

    chunks = chunk_documents(
        [document],
        max_chars=500,
        overlap_chars=50,
    )

    assert len(chunks) > 1
    assert all(chunk.source == "test.md" for chunk in chunks)
    assert all(chunk.heading == "Section" for chunk in chunks)


def test_chunk_ids_are_unique_when_a_heading_repeats() -> None:
    documents = [
        Document(source="k/a.md", title="A", heading="Grain", content="first"),
        Document(source="k/a.md", title="A", heading="Grain", content="second"),
        Document(source="k/b.md", title="B", heading="Grain", content="other file"),
    ]

    ids = [chunk.id for chunk in chunk_documents(documents)]

    assert ids == ["k/a.md:Grain:0", "k/a.md:Grain#2:0", "k/b.md:Grain:0"]


def test_knowledge_base_chunk_ids_are_unique() -> None:
    root = Path(__file__).resolve().parents[1] / "knowledge"
    documents = [d for p in load_markdown_files(root) for d in parse_markdown(p)]
    ids = [chunk.id for chunk in chunk_documents(documents)]

    assert len(ids) == len(set(ids))


def test_chunk_id_suffix_skips_a_heading_that_already_uses_it() -> None:
    headings = ["Grain", "Grain", "Grain#2"]
    documents = [Document(source="a.md", title="A", heading=h, content=h) for h in headings]

    ids = [chunk.id for chunk in chunk_documents(documents)]

    assert ids[:2] == ["a.md:Grain:0", "a.md:Grain#2:0"]
    assert len(set(ids)) == 3


def test_default_source_uses_forward_slashes(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "a.md"
    path.parent.mkdir()
    path.write_text("# A\n\nbody\n", encoding="utf-8")

    assert parse_markdown(path)[0].source == path.as_posix()


@pytest.mark.parametrize(
    "text",
    [
        "---\n\nIntro paragraph.\n\n---\n\n# H\n\nbody\n",
        "---\n\n# First\n\nIntro paragraph.\n\n---\n\n# Second\n\nbody\n",
    ],
)
def test_text_between_two_rules_is_not_frontmatter(tmp_path: Path, text: str) -> None:
    """Regression: a file that opened with a horizontal rule lost its first section."""
    path = tmp_path / "a.md"
    path.write_text(text, encoding="utf-8")

    contents = [document.content for document in parse_markdown(path)]

    assert contents == ["Intro paragraph.", "body"]


@pytest.mark.parametrize("block", ["", "# title: x\n# tags: []\n"])
def test_frontmatter_without_values_is_not_body_text(block: str) -> None:
    assert parse_frontmatter(f"---\n{block}---\n\n# Real\n") == ({}, "# Real\n")


def test_frontmatter_value_can_contain_dashes() -> None:
    metadata, body = parse_frontmatter("---\ntitle: A --- B\ntags: [x]\n---\n# H\n")

    assert metadata == {"title": "A --- B", "tags": ["x"]}
    assert body == "# H\n"


def test_frontmatter_survives_a_byte_order_mark_and_crlf(tmp_path: Path) -> None:
    path = tmp_path / "a.md"
    path.write_bytes(b"\xef\xbb\xbf---\r\ntitle: Real title\r\n---\r\n# H\r\n\r\nx\r\ny\r\n")

    (document,) = parse_markdown(path)

    assert document.title == "Real title"
    assert document.content == "x\ny"


def test_frontmatter_dates_become_json_safe_text() -> None:
    metadata, _ = parse_frontmatter("---\ndate: 2026-01-02\nseen: [2026-01-03]\n---\nbody")

    assert metadata == {"date": "2026-01-02", "seen": ["2026-01-03"]}
