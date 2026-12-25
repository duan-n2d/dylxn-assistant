"""YAML and CSV parsing rules. Text is sliced from the file, so it must stay exact."""

from pathlib import Path

import pytest
import yaml

from de_assistant.ingestion.chunker import DEFAULT_MAX_CHARS, chunk_documents
from de_assistant.ingestion.corpus import load_corpus
from de_assistant.ingestion.models import Document
from de_assistant.ingestion.structured import GROUP_CHARS, parse_csv, parse_yaml

LONG = "x" * 700


def parse(tmp_path: Path, name: str, text: str) -> list[Document]:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="")
    return (parse_csv if name.endswith(".csv") else parse_yaml)(path, f"knowledge/{name}")


def headings(documents: list[Document]) -> list[str | None]:
    return [document.heading for document in documents]


# --- YAML --------------------------------------------------------------------


def test_small_yaml_is_one_section_with_its_exact_text(tmp_path: Path) -> None:
    text = (
        "# Chủ sở hữu: team Finance\nversion: 2\nmodels:\n  - name: fct_orders  # one row per order"
    )

    (document,) = parse(tmp_path, "schema.yml", text + "\n")

    assert document.content == text
    assert (document.title, document.heading) == ("schema.yml", None)
    assert document.source == "knowledge/schema.yml"


DBT_SCHEMA = f"""# Finance models
version: 2

models:
  # Orders: one row per order line.
  - name: fct_orders
    description: {LONG}
    # still about fct_orders
  - name: dim_customer
    description: {LONG}
  - description: {LONG}

exposures:
  weekly_report: {{owner: finance}}
"""


def test_large_yaml_is_split_by_named_item(tmp_path: Path) -> None:
    documents = parse(tmp_path, "schema.yml", DBT_SCHEMA)

    assert headings(documents) == [
        "models › fct_orders",
        "models › dim_customer",
        "models › [3]",
        "exposures",
    ]
    first, second, *_ = (document.content for document in documents)
    # The short preamble joins the first section instead of becoming a tiny chunk.
    assert first.startswith("models › fct_orders\n# Finance models\nversion: 2\n")
    assert "# Orders: one row per order line." in first
    assert "# still about fct_orders" in first
    assert second.startswith("models › dim_customer\n  - name: dim_customer")


def test_no_line_is_lost_or_repeated_when_yaml_is_split(tmp_path: Path) -> None:
    documents = parse(tmp_path, "schema.yml", DBT_SCHEMA)

    lines = [line for d in documents for line in d.content.split("\n")[1:] if line.strip()]

    assert lines == [line for line in DBT_SCHEMA.split("\n") if line.strip()]


def test_comment_above_an_item_moves_with_it(tmp_path: Path) -> None:
    text = f"- name: a\n  text: {LONG}\n# about b\n-\n  name: b\n  text: {LONG}\n- name: c\n  text: {LONG}\n"

    documents = parse(tmp_path, "list.yaml", text)

    assert headings(documents) == ["a", "b", "c"]
    assert documents[1].content.startswith("b\n# about b\n-\n  name: b")


def test_glossary_of_scalars_is_grouped_not_one_chunk_per_line(tmp_path: Path) -> None:
    text = "".join(f"term_{n}: {'y' * 90}\n" for n in range(40))

    documents = parse(tmp_path, "glossary.yaml", text)

    assert 4 <= len(documents) <= 6
    assert "\n".join(document.content for document in documents) == text.rstrip()


def test_long_yaml_section_repeats_its_heading_in_every_part(tmp_path: Path) -> None:
    columns = "".join(f"      - name: column_{n}\n        type: varchar\n" for n in range(120))
    text = f"models:\n  - name: wide\n    columns:\n{columns}  - name: small\n    note: ok\n"

    documents = parse(tmp_path, "schema.yml", text)
    wide = [document for document in documents if document.heading == "models › wide"]

    assert len(wide) > 3
    assert all(document.content.startswith("models › wide\n") for document in wide)
    # The chunker finds nothing left to cut, so no line is broken in the middle.
    assert len(chunk_documents(documents)) == len(documents)


def pieces_of(documents: list[Document], text: str) -> list[Document]:
    return [document for document in documents if text in document.content]


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("|\n" + "  about {key} and its owner\n" * 80, id="block"),
        pytest.param("about {key} and its owner " * 80 + "\n", id="one-long-line"),
    ],
)
def test_every_part_of_a_long_top_level_text_names_its_key(tmp_path: Path, value: str) -> None:
    """Regression: the second half of `cdc` was stored without a key, next to `scd`."""
    text = "".join(f"{key}: {value.format(key=key)}" for key in ("cdc", "scd"))

    documents = parse(tmp_path, "runbook.yaml", text)

    assert set(headings(documents)) == {"cdc", "scd"}
    for key in ("cdc", "scd"):
        parts = pieces_of(documents, f"about {key}")
        assert len(parts) > 1
        assert all(part.content.startswith(f"{key}\n") for part in parts)
    assert not set(map(id, pieces_of(documents, "about cdc"))) & set(
        map(id, pieces_of(documents, "about scd"))
    )
    assert "\n".join(d.content.partition("\n")[2] for d in documents).split() == text.split()
    assert len(chunk_documents(documents)) == len(documents)


def test_short_scalars_are_never_cut_apart(tmp_path: Path) -> None:
    text = "".join(f"k{n}: |\n" + f"  text of k{n}\n" * 25 for n in range(8))

    documents = parse(tmp_path, "a.yaml", text)

    for n in range(8):
        (document,) = pieces_of(documents, f"text of k{n}")
        assert document.content.count(f"text of k{n}") == 25
        assert f"k{n}: |" in document.content


def test_document_markers_inside_a_block_scalar_are_text(tmp_path: Path) -> None:
    text = "example: |\n  ---\n  title: x\n  ---\nstub: |\n  def f():\n      ..."

    (document,) = parse(tmp_path, "a.yaml", f"---\n{text}\n...\n")

    assert document.content == text


def test_multi_document_yaml(tmp_path: Path) -> None:
    text = "---\nname: orders\nowner: finance\n---\n# second\nowner: sales\n---\n...\n"

    documents = parse(tmp_path, "contracts.yaml", text)

    assert headings(documents) == ["orders", "document 2"]
    assert [document.content for document in documents] == [
        "name: orders\nowner: finance",
        "# second\nowner: sales",
    ]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{{a: {LONG}, b: {LONG}, c: {LONG}}}\n", id="flow-style"),
        pytest.param(
            f"- &a\n  name: x\n  t: {LONG}\n- name: y\n  t: {LONG}\n- *a\n- name: z\n  t: {LONG}\n",
            id="aliased-item",
        ),
    ],
)
def test_yaml_that_cannot_be_split_by_line_stays_together(tmp_path: Path, text: str) -> None:
    documents = parse(tmp_path, "a.yaml", text)

    assert set(headings(documents)) == {None}
    assert "".join(d.content for d in documents).count(LONG) == text.count(LONG)


def test_inline_list_and_aliased_value_are_single_entries(tmp_path: Path) -> None:
    text = (
        f"base: &b\n  - name: x\n    t: {LONG}\n  - name: y\n    t: {LONG}\n"
        f"inline: [{{name: p}}, {{name: q}}]\nagain: *b\nlast:\n  t: {LONG}\n"
    )

    documents = parse(tmp_path, "a.yaml", text)

    assert headings(documents) == ["base › x", "base › y", "inline", "again", "last"]
    assert documents[3].content == "again\nagain: *b"


def test_custom_tags_are_text_and_never_run(tmp_path: Path) -> None:
    text = "password: !vault abc\nrun: !!python/object/apply:os.system ['exit 1']\nref: !ref orders"

    (document,) = parse(tmp_path, "a.yaml", text)

    assert document.content == text


def test_unicode_line_separator_does_not_shift_sections(tmp_path: Path) -> None:
    text = f'a:\n  t: "one\u2028two {LONG}"\nb:\n  t: {LONG}\nc:\n  t: {LONG}\n'

    documents = parse(tmp_path, "a.yaml", text)

    assert headings(documents) == ["a", "b", "c"]
    assert documents[1].content == f"b\nb:\n  t: {LONG}"


@pytest.mark.parametrize("text", ["", "# only a comment\n", "---\n---\n"])
def test_yaml_without_data_is_empty(tmp_path: Path, text: str) -> None:
    assert parse(tmp_path, "a.yaml", text) == []


@pytest.mark.parametrize("text", ["a:\n\t- b\n", "a: [1, 2\n", "{% if x %}\na: 1\n{% endif %}\n"])
def test_malformed_yaml_is_an_error(tmp_path: Path, text: str) -> None:
    with pytest.raises(yaml.YAMLError):
        parse(tmp_path, "a.yaml", text)


# --- CSV ---------------------------------------------------------------------


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_csv_rows_name_their_columns(tmp_path: Path, delimiter: str) -> None:
    rows = [["term", "nghĩa", "owner"], ["CDC", "bắt thay đổi dữ liệu", ""], ["SCD", "chiều", "BI"]]
    text = "\ufeff" + "\r\n".join(delimiter.join(row) for row in rows) + "\r\n"

    (document,) = parse(tmp_path, "glossary.csv", text)

    assert document.content == (
        "term: CDC\nnghĩa: bắt thay đổi dữ liệu\n\nterm: SCD\nnghĩa: chiều\nowner: BI"
    )
    assert (document.title, document.heading) == ("glossary.csv", "rows 2-3")


def test_single_column_csv(tmp_path: Path) -> None:
    (document,) = parse(tmp_path, "terms.csv", "term\nHNSW\n")

    assert (document.content, document.heading) == ("term: HNSW", "row 2")


def test_single_column_csv_keeps_commas_as_text(tmp_path: Path) -> None:
    documents = parse(tmp_path, "a.csv", "note\nfirst, second\nthird\n")

    assert [d.content for d in documents] == ["note: first, second\n\nnote: third"]


def test_delimiter_has_to_fit_every_row(tmp_path: Path) -> None:
    """The commas give the header more cells, but only the semicolon fits the rows."""
    text = "Tên;Mô tả (ngắn, gọn, rõ)\nCDC;Bắt thay đổi\n"

    (document,) = parse(tmp_path, "a.csv", text)

    assert document.content == "Tên: CDC\nMô tả (ngắn, gọn, rõ): Bắt thay đổi"


AMBIGUOUS = "Chỉ tiêu;Giá trị (tr, đ)\nDoanh thu;1,5\n"


def test_ambiguous_delimiter_is_rejected_not_guessed(tmp_path: Path) -> None:
    """Regression: this was read with commas, which put "Doanh thu;1" in one cell."""
    with pytest.raises(ValueError, match="more than one delimiter fits.*sep="):
        parse(tmp_path, "a.csv", AMBIGUOUS)


def test_excel_sep_line_settles_the_delimiter(tmp_path: Path) -> None:
    (document,) = parse(tmp_path, "a.csv", "sep=;\n" + AMBIGUOUS)

    assert document.content == "Chỉ tiêu: Doanh thu\nGiá trị (tr, đ): 1,5"
    assert document.heading == "row 3"


def test_quoted_delimiters_and_newlines_stay_in_the_cell(tmp_path: Path) -> None:
    (document,) = parse(tmp_path, "a.csv", 'k,v\na,"one, two\nthree ""four"""\nb,2\n')

    assert document.content == 'k: a\nv: one, two\nthree "four"\n\nk: b\nv: 2'
    assert document.heading == "rows 2-3"


def test_csv_header_gaps_and_duplicates_keep_every_value(tmp_path: Path) -> None:
    (document,) = parse(tmp_path, "a.csv", "x,,x\n1,2,3\n")

    assert document.content == "x: 1\ncolumn_2: 2\nx: 3"


def test_csv_rows_are_grouped_and_numbered_like_a_spreadsheet(tmp_path: Path) -> None:
    text = "k,v\n\n" + "".join(f"{n},{'y' * 300}\n" for n in range(10)) + ",\n"

    documents = parse(tmp_path, "a.csv", text)

    assert headings(documents) == ["rows 3-5", "rows 6-8", "rows 9-11", "row 12"]
    assert all(len(document.content) <= GROUP_CHARS for document in documents)
    assert len(chunk_documents(documents)) == 4


@pytest.mark.parametrize("text", ["", "\n\n", "a,b\n", "a,b\n,\n\n"])
def test_csv_without_rows_is_empty(tmp_path: Path, text: str) -> None:
    assert parse(tmp_path, "a.csv", text) == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a,b\n1,2\n1,2,3\n", "row 3 has 3 cells, the header has 2"),
        ("a,b\n1\n", "row 2 has 1 cells"),
        ('a,b\n1,"never closed\n', "unexpected end of data"),
    ],
)
def test_malformed_csv_is_an_error(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(Exception, match=message):
        parse(tmp_path, "a.csv", text)


# --- Together ----------------------------------------------------------------


def test_corpus_mixes_formats_and_survives_bad_ones(tmp_path: Path) -> None:
    files = {
        "a.md": "# A\n\nnote\n",
        "b.CSV": "k,v\n1,2\n",
        "c.yml": "k: v\n",
        "bad.csv": "k,v\n1\n",
        "bad.yaml": "k: [\n",
        "deep.yaml": "[" * 5000,
        "ignored.txt": "text",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")

    corpus = load_corpus(tmp_path)

    root = tmp_path.name
    assert corpus.indexed == [f"{root}/a.md", f"{root}/b.CSV", f"{root}/c.yml"]
    assert sorted(corpus.failures) == [f"{root}/bad.csv", f"{root}/bad.yaml", f"{root}/deep.yaml"]
    assert all(len(chunk.content) <= DEFAULT_MAX_CHARS for chunk in corpus.chunks)
