"""Vector search is exact, repeatable, and never serves a stale index."""

import numpy as np
import pytest

from app.ingestion.chunk import Chunk
from app.retrieval import store
from fakes import FakeCollection, unit


def _chunk(i, tags=("public",), doc="d"):
    return Chunk(chunk_id=f"{doc}::{i}", doc_id=doc, title=doc, text=f"text {i}", page=1,
                 section="1", source_path="x", access_tags=list(tags))


@pytest.fixture
def col(monkeypatch):
    fake = FakeCollection()
    monkeypatch.setattr(store, "collection", lambda: fake)
    monkeypatch.setattr(store, "_vector_cache", None)
    return fake


def test_returns_the_true_top_k_in_order(col):
    rng = np.random.default_rng(0)
    vecs = [unit(v) for v in rng.normal(size=(300, 8))]
    tags = ["hr" if i % 3 == 0 else "public" for i in range(300)]
    store.add_chunks([_chunk(i, [t]) for i, t in enumerate(tags)], vecs)
    q = unit(rng.normal(size=8))
    want = sorted((i for i in range(300) if tags[i] == "public"),
                  key=lambda i: -float(np.dot(vecs[i], q)))[:30]
    hits = store.vector_search(q, 30, allowed_tags=["public"])
    assert [h["chunk_id"] for h in hits] == [f"d::{i}" for i in want]
    assert hits[0]["vector_score"] == pytest.approx(float(np.dot(vecs[want[0]], q)), abs=1e-5)
    assert hits[0]["text"] == f"text {want[0]}" and hits[0]["meta"]["access_tags"] == "public"


def test_equal_scores_keep_a_fixed_order(col):
    store.add_chunks([_chunk(i) for i in range(50)], [unit([1, 0])] * 50)
    hits = store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])
    assert [h["chunk_id"] for h in hits] == [f"d::{i}" for i in range(5)]


def test_added_chunks_are_found_by_the_next_search(col):
    store.add_chunks([_chunk(0)], [unit([0, 1])])
    assert len(store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])) == 1
    store.add_chunks([_chunk(1)], [unit([1, 0])])
    hits = store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])
    assert [h["chunk_id"] for h in hits] == ["d::1", "d::0"]


def test_reset_forgets_the_old_chunks(col, monkeypatch):
    store.add_chunks([_chunk(0)], [unit([1, 0])])
    assert store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])

    class Client:
        def delete_collection(self, name):
            col.rows.clear()

    monkeypatch.setattr(store, "_client", lambda: Client())
    store.reset_collection()
    with pytest.raises(store.IndexMissing):
        store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])


def test_the_index_is_read_once(col, monkeypatch):
    store.add_chunks([_chunk(0)], [unit([1, 0])])
    reads = []
    real = col.get
    monkeypatch.setattr(col, "get", lambda **k: reads.append(1) or real(**k))
    for _ in range(3):
        store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])
    assert len(reads) == 1


def test_an_empty_index_is_an_error_but_an_unknown_tag_finds_nothing(col):
    with pytest.raises(store.IndexMissing):
        store.vector_search(unit([1, 0]), 5, allowed_tags=["public"])
    store.add_chunks([_chunk(0)], [unit([1, 0])])
    assert store.vector_search(unit([1, 0]), 5, allowed_tags=["nobody"]) == []
