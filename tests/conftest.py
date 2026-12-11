"""Shared pytest fixtures for the rag-mcp test suite."""

import pytest

from rag_mcp.store import VectorStore


@pytest.fixture(autouse=True)
def _close_vector_stores(monkeypatch):
    """Close VectorStores created during each test.

    A chromadb PersistentClient holds ~6 file descriptors (SQLite main,
    WAL, SHM) until close() is called, and garbage collection releases
    nothing. Without this, a full run accumulates ~300 fds across its
    ~30 tmp stores and cannot finish under the stock macOS default limit
    (ulimit -n 256) — including on GitHub's macOS runners.
    """
    created: list[VectorStore] = []
    original_init = VectorStore.__init__

    def tracking_init(self: VectorStore, persist_dir: str) -> None:
        original_init(self, persist_dir)
        created.append(self)

    monkeypatch.setattr(VectorStore, "__init__", tracking_init)
    yield
    for store in created:
        store.close()
