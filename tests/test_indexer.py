"""Index sync against a real on-disk Qdrant and SQLite FTS5, with fake vectors."""

import hashlib
import importlib.util
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from de_assistant.ingestion.corpus import load_corpus
from de_assistant.retrieval import indexer, keyword_store, vector_store
from de_assistant.retrieval.keyword_store import keyword_search
from de_assistant.retrieval.vector_store import get_client, read_payloads, search

ROOT = Path(__file__).resolve().parents[1]


class FakeEmbedder:
    """One fixed unit vector per text; records what it was asked to embed."""

    def __init__(self, size: int = 8, salt: str = "", fail_on_call: int | None = None) -> None:
        self.size, self.salt, self.fail_on_call = size, salt, fail_on_call
        self.calls = 0
        self.texts: list[str] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.calls == self.fail_on_call:
            raise RuntimeError("embedding interrupted")
        self.texts += texts
        return [self.vector(text) for text in texts]

    def vector(self, text: str) -> list[float]:
        raw = hashlib.shake_256((self.salt + text).encode("utf-8")).digest(self.size)
        values = [byte - 127.5 for byte in raw]
        norm = sum(value * value for value in values) ** 0.5
        return [value / norm for value in values]


class LocalIndex:
    """A knowledge folder with its two indexes. Every step reopens Qdrant from disk."""

    def __init__(self, path: Path) -> None:
        self.knowledge = path / "knowledge"
        self.knowledge.mkdir()
        self.qdrant = path / "qdrant"
        self.db = path / "fts.db"

    def write(self, name: str, text: str) -> None:
        path = self.knowledge / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def sync(self, embed: FakeEmbedder | None = None, model: str = "model-a"):
        with closing(get_client(self.qdrant)) as client:
            return indexer.sync_index(
                client,
                load_corpus(self.knowledge),
                embed=embed or FakeEmbedder(),
                embedding_model=model,
                db_path=self.db,
            )

    def ids(self) -> list[str]:
        """Chunk ids, after checking that both indexes hold the same ones."""
        with closing(get_client(self.qdrant)) as client:
            vectors = sorted(p["chunk_id"] for p in read_payloads(client).values())
        with closing(sqlite3.connect(self.db)) as connection:
            rows = connection.execute("SELECT chunk_id FROM chunks_fts").fetchall()
        assert vectors == sorted(row[0] for row in rows)
        return vectors


@pytest.fixture
def index(tmp_path: Path) -> LocalIndex:
    index = LocalIndex(tmp_path)
    index.write("a.md", "# A\n\nalpha\n\n## More\n\nmore alpha\n")
    index.write("b.md", "# B\n\nzebra\n")
    index.sync()
    return index


def test_first_build_then_no_work(index: LocalIndex) -> None:
    before = index.ids()
    embed = FakeEmbedder()

    report = index.sync(embed)

    assert before == ["knowledge/a.md:A:0", "knowledge/a.md:More:0", "knowledge/b.md:B:0"]
    assert index.ids() == before
    assert embed.calls == 0
    assert (report.added, report.updated, report.deleted, report.unchanged) == (0, 0, 0, 3)


def test_edit_embeds_only_the_changed_chunk(index: LocalIndex) -> None:
    index.write("a.md", "# A\n\nalpha\n\n## More\n\nedited\n")
    embed = FakeEmbedder()

    report = index.sync(embed)

    assert embed.texts == ["edited"]
    assert (report.added, report.updated, report.unchanged) == (0, 1, 2)
    assert [row["content"] for row in keyword_search("edited", db_path=index.db)] == ["edited"]


def test_frontmatter_edit_updates_the_stored_metadata(index: LocalIndex) -> None:
    index.write("b.md", "---\ndomain: animals\nupdated: 2026-01-02\n---\n# B\n\nzebra\n")

    index.sync()

    with closing(get_client(index.qdrant)) as client:
        (payload,) = [p for p in read_payloads(client).values() if p["source"].endswith("b.md")]
    assert payload["metadata"]["domain"] == "animals"
    assert payload["metadata"]["updated"] == "2026-01-02"
    assert index.sync().unchanged == 3


def test_deleted_text_is_no_longer_retrievable(index: LocalIndex) -> None:
    """Regression: chunks of a deleted file stayed in Qdrant and ranked first."""
    (index.knowledge / "b.md").unlink()

    report = index.sync()

    assert report.deleted == 1
    assert index.ids() == ["knowledge/a.md:A:0", "knowledge/a.md:More:0"]
    with closing(get_client(index.qdrant)) as client:
        hits = search(client, FakeEmbedder().vector("zebra"))
    assert "zebra" not in [hit.payload["content"] for hit in hits]


def test_renamed_file_and_heading_leave_nothing_behind(index: LocalIndex) -> None:
    (index.knowledge / "b.md").rename(index.knowledge / "c.md")
    index.write("a.md", "# A\n\nalpha\n\n## Renamed\n\nmore alpha\n")

    index.sync()

    assert index.ids() == ["knowledge/a.md:A:0", "knowledge/a.md:Renamed:0", "knowledge/c.md:B:0"]


def test_adding_the_same_file_twice_adds_nothing(index: LocalIndex) -> None:
    before = index.ids()
    index.write("copy of b.md", "# B\n\nzebra\n")
    embed = FakeEmbedder()

    index.sync(embed)

    assert index.ids() == before
    assert embed.calls == 0


def test_deleting_the_kept_copy_promotes_the_other(index: LocalIndex) -> None:
    index.write("z.md", "# B\n\nzebra\n")
    index.sync()
    (index.knowledge / "b.md").unlink()

    index.sync()

    assert "knowledge/z.md:B:0" in index.ids()


def test_broken_file_keeps_its_last_good_chunks(index: LocalIndex) -> None:
    before = index.ids()
    index.write("b.md", "---\ntitle: [unclosed\n---\n# B\n\nzebra\n")
    index.write("a.md", "# A\n\nalpha\n\n## More\n\nedited\n")

    report = index.sync()

    assert report.retained == 1
    assert index.ids() == before
    assert keyword_search("zebra", db_path=index.db)
    assert keyword_search("edited", db_path=index.db)


def test_unreadable_folder_is_not_treated_as_deleted(index: LocalIndex, lock_folder) -> None:
    index.write("sub/deep/c.md", "# C\n\nkeep me\n")
    index.sync()
    before = index.ids()
    lock_folder(index.knowledge / "sub")

    report = index.sync()

    assert (report.retained, report.deleted) == (1, 0)
    assert index.ids() == before


@pytest.mark.parametrize("size", [8, 16])
def test_new_embedding_model_rebuilds_everything(index: LocalIndex, size: int) -> None:
    """Vectors of two models must never share a collection, even with the same size."""
    index.write("b.md", "---\ntitle: [unclosed\n---\n# B\n\nzebra\n")
    index.write("gone.md", "# Gone\n\ngone\n")
    index.sync()
    (index.knowledge / "gone.md").unlink()
    embed = FakeEmbedder(size, salt="b")

    report = index.sync(embed, model="model-b")

    assert report.rebuilt
    # "zebra" comes from the stored copy: its file is broken at the moment.
    assert sorted(embed.texts) == ["alpha", "more alpha", "zebra"]
    assert len(index.ids()) == 3
    with closing(get_client(index.qdrant)) as client:
        (hit,) = search(client, embed.vector("zebra"), limit=1)
    assert hit.payload["content"] == "zebra"
    assert hit.score == pytest.approx(1.0)


def test_new_vector_size_under_the_same_model_name_rebuilds(index: LocalIndex) -> None:
    index.write("c.md", "# C\n\nnew\n")
    embed = FakeEmbedder(16)

    report = index.sync(embed)

    assert report.rebuilt
    assert len(index.ids()) == 4


def test_model_that_fails_to_load_does_not_cost_the_old_index(index: LocalIndex) -> None:
    before = index.ids()

    with pytest.raises(RuntimeError):
        index.sync(FakeEmbedder(fail_on_call=1), model="model-b")

    assert index.ids() == before


def test_index_from_the_old_build_script_is_migrated(tmp_path: Path) -> None:
    """Old Windows builds stored backslash ids and no model name."""
    index = LocalIndex(tmp_path)
    index.write("sub/a.md", "# A\n\nalpha\n")
    old = {"chunk_id": r"knowledge\sub\a.md:A:0", "source": r"knowledge\sub\a.md", "content": "x"}
    with closing(get_client(index.qdrant)) as client:
        vector_store.create_collection(client, vector_size=8)
        vector_store.upsert_payloads(client, [old], [FakeEmbedder().vector("x")])

    assert index.sync().rebuilt
    assert index.ids() == ["knowledge/sub/a.md:A:0"]


def test_old_windows_index_keeps_the_last_good_chunks_of_a_broken_file(tmp_path: Path) -> None:
    index = LocalIndex(tmp_path)
    index.write("a.md", "# A\n\nalpha\n")
    index.write("sub/b.md", "---\ntitle: [unclosed\n---\n# B\n\nzebra\n")
    source = r"knowledge\sub\b.md"
    old = {
        "chunk_id": rf"{source}:C:\temp:0",
        "source": source,
        "title": "B",
        "heading": r"C:\temp",
        "content": "zebra",
        "metadata": {"source": source, "chunk_index": 0},
    }
    with closing(get_client(index.qdrant)) as client:
        vector_store.create_collection(client, vector_size=8)
        vector_store.upsert_payloads(client, [old], [FakeEmbedder().vector("zebra")])
    keyword_store.index_chunks([old], index.db)

    index.sync()

    # Only the path changes; a backslash in the heading is part of the text.
    assert index.ids() == ["knowledge/a.md:A:0", r"knowledge/sub/b.md:C:\temp:0"]
    (row,) = keyword_search("zebra", db_path=index.db)
    assert row["metadata"]["source"] == "knowledge/sub/b.md"
    assert index.sync().unchanged == 2


def test_interrupted_rebuild_keeps_the_last_good_chunks_of_a_broken_file(
    index: LocalIndex, monkeypatch
) -> None:
    """Qdrant has lost them by then; the keyword index still has them."""
    before = index.ids()
    index.write("b.md", "---\ntitle: [unclosed\n---\n# B\n\nzebra\n")
    monkeypatch.setattr(indexer, "EMBED_BATCH", 1)
    with pytest.raises(RuntimeError):
        index.sync(FakeEmbedder(fail_on_call=2), model="model-b")

    report = index.sync(model="model-b")

    assert report.retained == 1
    assert index.ids() == before
    assert index.sync(model="model-b").unchanged == 3


def test_payloads_are_read_beyond_the_first_page() -> None:
    payloads = [{"chunk_id": str(n)} for n in range(1001)]
    with closing(QdrantClient(":memory:")) as client:
        vector_store.create_collection(client, vector_size=2)
        vector_store.upsert_payloads(client, payloads, [[1.0, 0.0]] * len(payloads))

        assert len(read_payloads(client)) == 1001


def fail(*_args, **_kwargs):
    raise RuntimeError("stopped here")


@pytest.mark.parametrize("model", ["model-a", "model-b"])
@pytest.mark.parametrize("step", ["second batch", "delete", "before keyword", "during keyword"])
def test_next_run_repairs_an_interrupted_one(
    index: LocalIndex, monkeypatch, step: str, model: str
) -> None:
    index.write("a.md", "# A\n\nalpha edited\n\n## New\n\nnew section\n")
    (index.knowledge / "b.md").unlink()
    embed = FakeEmbedder(fail_on_call=2 if step == "second batch" else None)

    with monkeypatch.context() as patch:
        patch.setattr(indexer, "EMBED_BATCH", 1)
        if step == "delete":
            patch.setattr(indexer, "delete_points", fail)
            patch.setattr(vector_store, "delete_points", fail)
        if step == "before keyword":
            patch.setattr(indexer, "index_chunks", fail)
        if step == "during keyword":
            patch.setattr(keyword_store.json, "dumps", fail_on_second_row(keyword_store.json.dumps))
        with pytest.raises(RuntimeError):
            index.sync(embed, model)

    with pytest.raises(RuntimeError, match="interrupted"):
        keyword_search("zebra", db_path=index.db)
    index.sync(model=model)

    assert index.ids() == ["knowledge/a.md:A:0", "knowledge/a.md:New:0"]
    assert keyword_search("edited", db_path=index.db)
    assert not keyword_search("zebra", db_path=index.db)


def fail_on_second_row(dumps):
    """Fail inside the SQLite transaction; index_chunks is the only caller with this signature."""
    rows = []

    def patched(value, **kwargs):
        if kwargs == {"ensure_ascii": False} and isinstance(value, dict):
            rows.append(value)
            if len(rows) == 2:
                raise RuntimeError("stopped here")
        return dumps(value, **kwargs)

    return patched


def test_empty_corpus_is_refused(index: LocalIndex) -> None:
    before = index.ids()
    for path in index.knowledge.iterdir():
        path.unlink()

    with pytest.raises(ValueError, match="left unchanged"):
        index.sync()

    assert index.ids() == before


# --- scripts/build_index.py --------------------------------------------------


@pytest.fixture
def build(tmp_path: Path, monkeypatch):
    spec = importlib.util.spec_from_file_location("build_index", ROOT / "scripts/build_index.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    embed = FakeEmbedder()
    monkeypatch.setattr(script, "sync_index", lambda *args: indexer.sync_index(*args, embed=embed))
    monkeypatch.chdir(tmp_path)
    script.embed = embed
    return script


def test_build_exits_1_and_names_the_broken_file(tmp_path: Path, build, capsys) -> None:
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "a.md").write_text("# A\n\nalpha\n", encoding="utf-8")
    assert build.main() == 0

    (tmp_path / "knowledge" / "Bài 1.md").write_text("---\na: [\n---\nx", encoding="utf-8")
    assert build.main() == 1
    assert "knowledge/B" in capsys.readouterr().out.split("FAILED")[1]


def test_build_refuses_a_missing_or_empty_directory(tmp_path: Path, build) -> None:
    assert build.main() == 1
    (tmp_path / "knowledge").mkdir()
    assert build.main() == 1
    assert not (tmp_path / "data").exists()


def test_build_reports_a_damaged_keyword_index(tmp_path: Path, build, capsys) -> None:
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "a.md").write_text("# A\n\nalpha\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    damaged = tmp_path / "data" / "knowledge_fts.db"
    damaged.write_bytes(b"not a database" * 100)

    assert build.main() == 1
    assert "knowledge_fts.db is damaged" in capsys.readouterr().out
    assert build.embed.calls == 0

    damaged.unlink()  # also shows that the failed run does not keep the file open
    assert build.main() == 0


def test_build_reports_an_unreadable_knowledge_directory(
    tmp_path: Path, build, capsys, monkeypatch
) -> None:
    (tmp_path / "knowledge").mkdir()

    def denied(_path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("os.listdir", denied)

    assert build.main() == 1
    assert "Permission denied" in capsys.readouterr().out


def test_build_stops_before_embedding_when_the_index_is_in_use(
    tmp_path: Path, build, capsys
) -> None:
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "a.md").write_text("# A\n\nalpha\n", encoding="utf-8")

    with closing(get_client()):
        assert build.main() == 1

    assert build.embed.calls == 0
    assert "Stop the API" in capsys.readouterr().out


def test_build_without_changes_does_not_load_torch(tmp_path: Path, build) -> None:
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "a.md").write_text("# A\n\nalpha\n", encoding="utf-8")
    assert build.main() == 0

    code = (
        "import runpy, sys\n"
        "try:\n"
        f"    runpy.run_path({str(ROOT / 'scripts/build_index.py')!r}, run_name='__main__')\n"
        "except SystemExit as exc:\n"
        "    assert exc.code == 0, exc.code\n"
        "assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules\n"
    )
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True, timeout=120)


def test_structured_edit_delete_and_hybrid_parity(tmp_path: Path, monkeypatch) -> None:
    from de_assistant.retrieval import retriever

    index = LocalIndex(tmp_path)
    index.write("control.md", "# Control\n\nunchanged control")
    index.write("facts.yaml", "metric: 17\n")
    index.write("rows.csv", "name,count\nretainedrow,10\nremovedrow,20\n")
    index.sync()
    before = {row["chunk_id"]: row for row in keyword_store.read_chunks(index.db)}

    index.write("facts.yaml", "metric: 23\n")
    index.write("rows.csv", "name,count\nretainedrow,10\n")
    embed = FakeEmbedder()
    with monkeypatch.context() as patch:
        patch.setattr(indexer, "index_chunks", fail)
        with pytest.raises(RuntimeError, match="stopped here"):
            index.sync(embed)
    repair = FakeEmbedder()
    index.sync(repair)
    assert repair.calls == 0
    expected = {
        chunk.id: vector_store.chunk_payload(chunk) for chunk in load_corpus(index.knowledge).chunks
    }
    with closing(get_client(index.qdrant)) as client:
        vectors = {row["chunk_id"]: row for row in read_payloads(client).values()}
        assert vectors == expected
        assert {row["chunk_id"]: row for row in keyword_store.read_chunks(index.db)} == expected
        yaml_id = next(key for key in expected if "facts.yaml" in key)
        assert "17" in before[yaml_id]["content"]
        assert "23" in expected[yaml_id]["content"]
        assert all("removedrow" not in row["content"] for row in vectors.values())
        monkeypatch.setattr(retriever, "get_client", lambda: client)
        monkeypatch.setattr(retriever, "embed_query", embed.vector)
        monkeypatch.setattr(
            retriever,
            "keyword_search",
            lambda query, limit: keyword_search(query, limit, index.db),
        )
        hybrid = retriever.Retriever(limit=10, backend="local", min_score=-1)
        hits = hybrid.retrieve("metric 23 removedrow")
        assert {hit.chunk_id for hit in hits} == set(expected)
        for hit in hits:
            payload = expected[hit.chunk_id]
            assert (hit.content, hit.source, hit.title, hit.heading, hit.metadata) == (
                payload["content"],
                payload["source"],
                payload["title"],
                payload["heading"],
                payload["metadata"],
            )
    replay = FakeEmbedder()
    index.sync(replay)
    assert replay.calls == 0
    assert {row["chunk_id"]: row for row in keyword_store.read_chunks(index.db)} == expected


def test_cli_last_source_removed_keeps_old_index(tmp_path: Path, build, capsys) -> None:
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    source = knowledge / "last.md"
    source.write_text("# Last\n\nterminalmarker", encoding="utf-8")
    assert build.main() == 0
    before = keyword_store.read_chunks(keyword_store.DEFAULT_FTS_DB)
    source.unlink()
    assert build.main() == 1
    assert "left unchanged" in capsys.readouterr().out
    with closing(get_client()) as client:
        assert list(read_payloads(client).values()) == before
    assert keyword_search("terminalmarker")
    assert keyword_store.read_chunks(keyword_store.DEFAULT_FTS_DB) == before


@pytest.mark.parametrize("bad", [[], [[0.0]] * 3, [[float("nan")]] * 3, [[1.0], [1.0], [1.0, 2.0]]])
def test_bad_first_batch_preserves_both_indexes(index, bad):
    before = index.ids()
    with pytest.raises(ValueError):
        index.sync(lambda _: bad, model="other")
    assert index.ids() == before
    assert keyword_search("zebra", db_path=index.db)


def test_interruption_then_parse_failure_keeps_one_committed_version(index, monkeypatch):
    index.write("a.md", "# A\n\nx\n\n## Replacement\n\nlonger replacement\n")
    monkeypatch.setattr(indexer, "EMBED_BATCH", 1)
    with pytest.raises(RuntimeError):
        index.sync(FakeEmbedder(fail_on_call=2))
    with pytest.raises(RuntimeError, match="interrupted"):
        keyword_search("?", db_path=index.db)
    index.write("a.md", "---\ntitle: [\n---\ninvalid")
    assert index.sync().retained == 2
    assert len(keyword_search("alpha", db_path=index.db)) == 2
    assert not keyword_search("replacement", db_path=index.db)


def test_evaluation_refuses_stale_or_divergent_local_indexes(index):
    from de_assistant.evaluation import verified_local_chunks
    from de_assistant.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL

    index.sync(model=DEFAULT_EMBEDDING_MODEL)
    with closing(get_client(index.qdrant)) as client:
        assert len(verified_local_chunks(client, index.knowledge, index.db)) == 3
        index.write("b.md", "# B\n\nchanged")
        with pytest.raises(ValueError, match="disagree"):
            verified_local_chunks(client, index.knowledge, index.db)
        index.write("b.md", "# B\n\nzebra\n")
        with closing(sqlite3.connect(index.db)) as db:
            db.execute("UPDATE chunks_fts SET content='other'")
            db.commit()
        with pytest.raises(ValueError, match="disagree"):
            verified_local_chunks(client, index.knowledge, index.db)


def test_partial_first_version_never_becomes_last_good(index, monkeypatch):
    from de_assistant.retrieval import retriever

    index.write("new.md", "# A\n\npartial\n\n## B\n\nsecond part\n")
    monkeypatch.setattr(indexer, "EMBED_BATCH", 1)
    with pytest.raises(RuntimeError):
        index.sync(FakeEmbedder(fail_on_call=2))
    monkeypatch.setattr(retriever, "DEFAULT_FTS_DB", index.db)
    with closing(get_client(index.qdrant)) as client:
        monkeypatch.setattr(retriever, "get_client", lambda: client)
        with pytest.raises(RuntimeError, match="interrupted"):
            retriever.Retriever(mode="semantic", backend="local").retrieve("partial")
    index.write("new.md", "---\ntitle: [\n---\nbad")
    assert index.sync().retained == 0
    assert not keyword_search("partial", db_path=index.db)
