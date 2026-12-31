import importlib.util
from pathlib import Path

import pytest

from de_assistant.ingestion import corpus as corpus_module
from de_assistant.ingestion.corpus import load_corpus

ROOT = Path(__file__).resolve().parents[1]


def write(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def test_source_ids_do_not_depend_on_how_the_root_is_written(tmp_path: Path, monkeypatch) -> None:
    write(tmp_path / "knowledge" / "Mô hình" / "a.md", "# A\n\nbody\n")
    monkeypatch.chdir(tmp_path)

    for root in (
        "knowledge",
        "./knowledge",
        f"../{tmp_path.name}/knowledge",
        tmp_path / "knowledge",
    ):
        assert [c.id for c in load_corpus(root).chunks] == ["knowledge/Mô hình/a.md:A:0"]


def test_hidden_files_and_folders_are_skipped(tmp_path: Path) -> None:
    write(tmp_path / "a.md", "# A\n\nbody\n")
    write(tmp_path / ".obsidian" / "b.md", "# B\n\nbody\n")
    write(tmp_path / ".draft.md", "# C\n\nbody\n")

    assert load_corpus(tmp_path).indexed == [f"{tmp_path.name}/a.md"]


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("---\ntitle: [unclosed\n---\n# X\n\nbody\n", id="invalid-frontmatter"),
        pytest.param("---\ntitle: Bài 1: RAG\n---\n# X\n\nbody\n", id="colon-in-title"),
        pytest.param("# X\n\ncafé\n".encode("cp1252"), id="not-utf8"),
        pytest.param("# X\n\nbody\n".encode("utf-16"), id="utf16"),
        pytest.param(b"# X\n\nbo\x00dy\n", id="nul-byte"),
        pytest.param('---\ntitle: "\\ud800"\n---\n# X\n\nbody\n', id="text-sqlite-cannot-store"),
    ],
)
def test_malformed_file_is_reported_and_the_others_are_kept(
    tmp_path: Path, content: str | bytes
) -> None:
    write(tmp_path / "a.md", "# A\n\ngood\n")
    write(tmp_path / "bad.md", content)
    write(tmp_path / "c.md", "# C\n\nalso good\n")

    corpus = load_corpus(tmp_path)

    assert [chunk.content for chunk in corpus.chunks] == ["good", "also good"]
    assert list(corpus.failures) == [f"{tmp_path.name}/bad.md"]


def test_oversized_file_is_rejected_not_truncated(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(corpus_module, "MAX_FILE_BYTES", 20)
    write(tmp_path / "big.md", "# Big\n\n" + "x" * 30)

    corpus = load_corpus(tmp_path)

    assert corpus.chunks == []
    assert "limit is 20" in corpus.failures[f"{tmp_path.name}/big.md"]


def test_identical_files_are_indexed_once(tmp_path: Path) -> None:
    for name in ("b.md", "a.md", "c.md"):
        write(tmp_path / name, "# Same\n\nbody\n")
    write(tmp_path / "other.md", "# Same\n\nanother body\n")

    corpus = load_corpus(tmp_path)

    name = tmp_path.name
    assert corpus.indexed == [f"{name}/a.md", f"{name}/other.md"]
    assert corpus.duplicates == {f"{name}/b.md": f"{name}/a.md", f"{name}/c.md": f"{name}/a.md"}


def test_copy_with_the_other_yaml_suffix_is_a_duplicate(tmp_path: Path) -> None:
    for name in ("s.yml", "s.yaml", "s.csv"):
        write(tmp_path / name, "name: x\nowner: y\n")

    corpus = load_corpus(tmp_path)

    name = tmp_path.name
    assert corpus.duplicates == {f"{name}/s.yml": f"{name}/s.yaml"}
    # The same bytes read by another parser are not a copy.
    assert f"{name}/s.csv" in corpus.indexed


def test_files_without_text_are_reported_as_empty(tmp_path: Path) -> None:
    write(tmp_path / "blank.md", "")
    write(tmp_path / "headings.md", "# Only\n\n## Headings\n")

    corpus = load_corpus(tmp_path)

    assert len(corpus.empty) == 2
    assert (corpus.chunks, corpus.failures, corpus.duplicates) == ([], {}, {})


def test_unreadable_folder_is_a_failure_and_the_rest_is_read(tmp_path: Path, lock_folder) -> None:
    write(tmp_path / "a.md", "# A\n\nbody\n")
    write(tmp_path / "sub" / "b.md", "# B\n\nbody\n")
    write(tmp_path / ".git" / "c.md", "# C\n\nbody\n")
    lock_folder(tmp_path / "sub")

    corpus = load_corpus(tmp_path)

    name = tmp_path.name
    assert corpus.indexed == [f"{name}/a.md"]
    assert list(corpus.failures) == [f"{name}/sub/"]
    assert corpus.has_failed(f"{name}/sub/deep/b.md")
    assert not corpus.has_failed(f"{name}/subject.md")


def test_missing_directory_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_corpus(tmp_path / "nope")


def test_cloudflare_build_uploads_markdown_only(tmp_path: Path, monkeypatch) -> None:
    """Files indexed locally must not reach the cloud index unless they already did."""
    write(tmp_path / "knowledge" / "sub" / "a.md", "# A\n\nbody\n")
    write(tmp_path / "knowledge" / "private.csv", "name,note\nx,secret\n")
    write(tmp_path / "knowledge" / "private.yaml", "note: secret\n")
    spec = importlib.util.spec_from_file_location(
        "build_cloudflare_index", ROOT / "scripts" / "build_cloudflare_index.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    sent: list = []
    cloud = script.cloudflare
    monkeypatch.setattr(cloud, "embed", lambda texts: sent.append(texts) or [[0.0]] * len(texts))
    monkeypatch.setattr(cloud, "vectorize_upsert", sent.append)
    monkeypatch.setattr(cloud, "vectorize_delete", sent.append)
    monkeypatch.setattr(cloud, "d1_query", lambda sql, params=None: sent.append(params) or [])
    monkeypatch.chdir(tmp_path)

    assert script.main() == 0
    assert "secret" not in str(sent)
    assert "knowledge/sub/a.md:A:0" in str(sent)


def test_oversize_csv_row_and_alias_frontmatter_are_isolated(tmp_path):
    write(tmp_path / "large.csv", "term\n" + "a" * 2000)
    write(tmp_path / "alias.md", "---\nx: &val [1]\ny: *val\n---\nBody")
    write(tmp_path / "ok.md", "Ok")
    corpus = load_corpus(tmp_path)
    assert len(corpus.failures) == 2 and len(corpus.chunks) == 1
    assert corpus.chunks[0].content == "Ok"


def test_linked_files_are_excluded(tmp_path, monkeypatch):
    from de_assistant.ingestion.loader import load_markdown_files

    write(tmp_path / "linked.md", "Unrelated")
    write(tmp_path / "ok.md", "Allowed")
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda p: p.name == "linked.md" or original(p))
    assert load_markdown_files(tmp_path) == [tmp_path / "ok.md"]
    assert load_corpus(tmp_path).indexed == [tmp_path.name + "/ok.md"]
