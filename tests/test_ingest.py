"""Tests for rag_mcp.ingest module."""
from unittest.mock import patch

import ollama
import pytest

from rag_mcp.ingest import chunk_text, file_hash, sync_directory
from rag_mcp.store import VectorStore

EMBEDDINGS_HOST = "http://localhost:11434"
EMBEDDINGS_MODEL = "nomic-embed-text"


def test_chunk_text_short_text_single_chunk():
    """Text shorter than chunk_size returns unchanged as a single chunk."""
    text = "short text"
    assert chunk_text(text, chunk_size=100, overlap=10) == [text]


def test_chunk_text_splits_long_text_with_overlap():
    """Text longer than chunk_size splits into overlapping chunks."""
    text = "a" * 50 + "b" * 50
    chunks = chunk_text(text, chunk_size=60, overlap=10)
    assert len(chunks) > 1
    # tail of chunk n should be head of chunk n+1
    assert chunks[0][-10:] == chunks[1][:10]


def _fake_embeddings(texts, host, model):
    _fake_embeddings.calls.append(texts)
    return [[0.1, 0.2] for _ in texts]


_fake_embeddings.calls = []


def test_sync_first_time(tmp_path):
    """First sync of a new file counts as added and calls embeddings once."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("hello world")

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings) as mock_emb:
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert result == {"added": 1, "updated": 0, "deleted": 0, "unchanged": 0}
    mock_emb.assert_called_once_with(["hello world"], EMBEDDINGS_HOST, EMBEDDINGS_MODEL)

    meta = store.get_all_metadata("test")
    assert meta["metadatas"][0]["source"] == "a.md"


def test_sync_noop_resync(tmp_path):
    """Re-syncing an unchanged directory does not call embeddings again."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("hello world")

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings) as mock_emb:
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert result == {"added": 0, "updated": 0, "deleted": 0, "unchanged": 1}
    mock_emb.assert_not_called()


def test_sync_changed_file_resync(tmp_path):
    """Editing a file's content triggers re-embedding and updates its hash."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    md_file = docs_dir / "a.md"
    md_file.write_text("hello world")

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    old_hash = store.get_all_metadata("test")["metadatas"][0]["content_hash"]
    md_file.write_text("goodbye world, this content is different")

    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings) as mock_emb:
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert result == {"added": 0, "updated": 1, "deleted": 0, "unchanged": 0}
    mock_emb.assert_called_once_with(
        ["goodbye world, this content is different"],
        EMBEDDINGS_HOST,
        EMBEDDINGS_MODEL,
    )
    new_hash = store.get_all_metadata("test")["metadatas"][0]["content_hash"]
    assert new_hash != old_hash


def test_sync_deleted_file_resync(tmp_path):
    """Removing a file from disk removes its chunks from the store on resync."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    md_file = docs_dir / "a.md"
    md_file.write_text("hello world")

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    md_file.unlink()

    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert result == {"added": 0, "updated": 0, "deleted": 1, "unchanged": 0}
    meta = store.get_all_metadata("test")
    assert meta["ids"] == []


def _sync_all(store, docs_dir):
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        return sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )


def test_sync_frontmatter_reserved_keys_do_not_overwrite_source(tmp_path):
    """Frontmatter `source:`/`content_hash:`/`chunk_index:` must not displace sync keys.

    Regression: an Obsidian-style `source:` URL used to overwrite the file-path
    source in stored metadata, so every pass looked the file up by path, found
    nothing, re-added it, and purged the URL-labeled rows as orphans — the
    sync never converged.
    """
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "note.md").write_text(
        "---\n"
        "title: Real Title\n"
        "source: https://example.com/article\n"
        "content_hash: bogus\n"
        "chunk_index: 99\n"
        "---\n"
        "body text here\n"
    )

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    first = _sync_all(store, docs_dir)
    assert first == {"added": 1, "updated": 0, "deleted": 0, "unchanged": 0}

    meta = store.get_all_metadata("test")
    assert meta["metadatas"][0]["source"] == "note.md"
    assert meta["metadatas"][0]["chunk_index"] == 0
    assert meta["metadatas"][0]["title"] == "Real Title"
    assert meta["metadatas"][0]["content_hash"] != "bogus"

    second = _sync_all(store, docs_dir)
    assert second == {"added": 0, "updated": 0, "deleted": 0, "unchanged": 1}


def test_sync_empty_file_converges(tmp_path):
    """A frontmatter-only file stores nothing and settles as unchanged."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "empty.md").write_text('---\nsorting-spec: "order-asc: a-z"\n---\n')

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch(
        "rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings
    ) as mock_emb:
        first = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )
        second = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert first == {"added": 0, "updated": 0, "deleted": 0, "unchanged": 1}
    assert second == {"added": 0, "updated": 0, "deleted": 0, "unchanged": 1}
    mock_emb.assert_not_called()
    assert store.get_all_metadata("test")["ids"] == []


def test_sync_batches_embeddings_by_batch_size(tmp_path):
    """Staged chunks embed in consecutive batch_size slices, one upsert per batch."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("a" * 8000)  # 3 chunks
    (docs_dir / "b.md").write_text("b" * 4400)  # 2 chunks

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        with patch("rag_mcp.store.VectorStore.upsert") as mock_upsert:
            result = sync_directory(
                store,
                str(docs_dir),
                collection="test",
                embeddings_host=EMBEDDINGS_HOST,
                embeddings_model=EMBEDDINGS_MODEL,
                batch_size=2,
            )

    assert result == {"added": 2, "updated": 0, "deleted": 0, "unchanged": 0}
    assert [len(docs) for docs in _fake_embeddings.calls] == [2, 2, 1]
    assert mock_upsert.call_count == 3
    assert [len(c.kwargs["ids"]) for c in mock_upsert.call_args_list] == [2, 2, 1]
    first_batch_sources = [
        m["source"] for m in mock_upsert.call_args_list[0].kwargs["metadatas"]
    ]
    assert first_batch_sources == ["a.md", "a.md"]


def test_sync_small_corpus_single_embed_call(tmp_path):
    """At the default batch size a small corpus still makes exactly one embed call."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("short text\n" * 100)

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
        )

    assert len(_fake_embeddings.calls) == 1


def test_sync_embed_batch_failure_raises_with_pinned_message(tmp_path):
    """A rejected batch raises RuntimeError naming the batch, its size, and both settings."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("a" * 16000)  # 5 chunks

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    boom = ollama.ResponseError("too many tokens", 400)
    with patch(
        "rag_mcp.ingest.get_embeddings",
        side_effect=[
            [[0.1, 0.2], [0.1, 0.2]],
            boom,
        ],
    ):
        with pytest.raises(RuntimeError) as exc_info:
            sync_directory(
                store,
                str(docs_dir),
                collection="test",
                embeddings_host=EMBEDDINGS_HOST,
                embeddings_model=EMBEDDINGS_MODEL,
                batch_size=2,
            )

    message = str(exc_info.value)
    assert "embed batch 2/3" in message
    assert "(2 chunks)" in message
    assert "rejected by Ollama" in message
    assert "too many tokens (status code: 400)" in message
    assert "[embeddings] batch_size" in message
    assert "RAG_MCP_EMBEDDINGS_BATCH_SIZE" in message


def test_sync_failed_batch_keeps_earlier_batches(tmp_path):
    """When a later batch fails, earlier batches' chunks are already in the store and
    deletions of files removed from disk have not run."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("a" * 16000)  # 5 chunks

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )

    meta = store.get_all_metadata("test")
    assert sorted(meta["ids"]) == [f"a.md::{i}" for i in range(5)]

    (docs_dir / "gone.md").write_text("delete me")
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )
    meta = store.get_all_metadata("test")
    assert sorted(meta["ids"]) == sorted(
        ["gone.md::0"] + [f"a.md::{i}" for i in range(5)]
    )

    (docs_dir / "gone.md").unlink()
    (docs_dir / "c.md").write_text("c" * 16000)  # 5 chunks: batches (2, 2, 1)
    with patch(
        "rag_mcp.ingest.get_embeddings",
        side_effect=[
            [[0.1, 0.2], [0.1, 0.2]],
            ollama.ResponseError("too many tokens", 400),
        ],
    ):
        with pytest.raises(RuntimeError):
            sync_directory(
                store,
                str(docs_dir),
                collection="test",
                embeddings_host=EMBEDDINGS_HOST,
                embeddings_model=EMBEDDINGS_MODEL,
                batch_size=2,
            )

    meta = store.get_all_metadata("test")
    assert "c.md::0" in meta["ids"]
    assert "c.md::1" in meta["ids"]
    assert "gone.md::0" in meta["ids"]
    assert all(f"a.md::{i}" in meta["ids"] for i in range(5))


def test_sync_partial_upsert_resume(tmp_path):
    """A file whose tail batch never upserted is re-indexed on the next pass, then
    converges — the skip predicate is chunk-count-aware, not hash-only."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text("a" * 8000)  # 3 chunks

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    boom = ollama.ResponseError("too many tokens", 400)
    with patch(
        "rag_mcp.ingest.get_embeddings",
        side_effect=[
            [[0.1, 0.2], [0.1, 0.2]],
            boom,
        ],
    ):
        with pytest.raises(RuntimeError):
            sync_directory(
                store,
                str(docs_dir),
                collection="test",
                embeddings_host=EMBEDDINGS_HOST,
                embeddings_model=EMBEDDINGS_MODEL,
                batch_size=2,
            )

    meta = store.get_all_metadata("test")
    assert sorted(meta["ids"]) == ["a.md::0", "a.md::1"]
    assert meta["metadatas"][0]["content_hash"] == file_hash("a" * 8000)

    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )
    assert result == {"added": 0, "updated": 1, "deleted": 0, "unchanged": 0}
    assert [len(docs) for docs in _fake_embeddings.calls] == [2, 1]
    meta = store.get_all_metadata("test")
    assert sorted(meta["ids"]) == ["a.md::0", "a.md::1", "a.md::2"]

    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )
    assert result == {"added": 0, "updated": 0, "deleted": 0, "unchanged": 1}
    assert _fake_embeddings.calls == []


def test_sync_changed_file_partial_upsert_resumes(tmp_path):
    """A changed file whose old and new versions have the same chunk count is
    re-indexed on the next pass after a pass that died having upserted only
    its early chunks — the skip predicate compares every stored chunk's hash,
    not just the first (issue #7 review; amendment ledger #3)."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    old = "a" * 8000  # 3 chunks
    new = "b" * 8000  # 3 chunks: same count, different content
    (docs_dir / "a.md").write_text(old)

    store = VectorStore(persist_dir=str(tmp_path / "chroma"))
    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )
    assert result == {"added": 1, "updated": 0, "deleted": 0, "unchanged": 0}
    assert file_hash(old) != file_hash(new)

    # Simulate the re-index pass for the changed file dying after the batch
    # carrying chunk 0 upserted: chunk 0 carries the NEW digest, the tail
    # still carries the old one.
    (docs_dir / "a.md").write_text(new)
    store.upsert(
        "test",
        documents=[chunk_text(new)[0]],
        embeddings=[[0.1, 0.2]],
        ids=["a.md::0"],
        metadatas=[
            {"source": "a.md", "content_hash": file_hash(new), "chunk_index": 0}
        ],
    )

    _fake_embeddings.calls = []
    with patch("rag_mcp.ingest.get_embeddings", side_effect=_fake_embeddings):
        result = sync_directory(
            store,
            str(docs_dir),
            collection="test",
            embeddings_host=EMBEDDINGS_HOST,
            embeddings_model=EMBEDDINGS_MODEL,
            batch_size=2,
        )
    # Not unchanged: the file must re-index, and every stored chunk must end
    # with the new digest (no stale tail).
    assert result == {"added": 0, "updated": 1, "deleted": 0, "unchanged": 0}
    assert [len(docs) for docs in _fake_embeddings.calls] == [2, 1]
    meta = store.get_all_metadata("test")
    assert sorted(meta["ids"]) == ["a.md::0", "a.md::1", "a.md::2"]
    assert all(m["content_hash"] == file_hash(new) for m in meta["metadatas"])
