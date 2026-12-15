"""Retrieval tests that run without models or a real index.

The vector store and embedding model are replaced with small fakes, so these
check the logic — scoping, ranking, permissions — in milliseconds.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from app.retrieval import search as search_mod
from app.retrieval import store
from fakes import FakeCollection, unit as _unit  # noqa: E402


def _meta(doc, tags):
    """Metadata exactly as store.add_chunks writes it."""
    return {"doc_id": doc, "access_tags": ",".join(tags), **store._tag_fields(tags)}


ROWS = [
    {"id": "A::0", "text": "A governing law", "emb": _unit([1, 0, 0]),
     "meta": _meta("A", ["public"])},
    {"id": "A::1", "text": "A notices", "emb": _unit([0, 1, 0]),
     "meta": _meta("A", ["public"])},
    {"id": "A::2", "text": "A secret salary", "emb": _unit([0.9, 0.1, 0]),
     "meta": _meta("A", ["hr"])},
    {"id": "B::0", "text": "B governing law", "emb": _unit([1, 0, 0]),
     "meta": _meta("B", ["public"])},
]
EVERYONE = ["public", "hr"]   # sees every row above
PUBLIC = ["public"]


@pytest.fixture
def fake_store(monkeypatch):
    col = FakeCollection(ROWS)
    monkeypatch.setattr(store, "collection", lambda: col)
    return col


def test_scoped_vector_search_stays_inside_the_document(fake_store):
    hits = store.vector_search_in_docs(_unit([1, 0, 0]), k=10, doc_ids=["A"],
                                       allowed_tags=EVERYONE)
    assert {h["meta"]["doc_id"] for h in hits} == {"A"}
    assert hits[0]["chunk_id"] == "A::0"          # most similar first


def test_scoped_vector_search_respects_k(fake_store):
    assert len(store.vector_search_in_docs(_unit([1, 0, 0]), k=1, doc_ids=["A"],
                                           allowed_tags=EVERYONE)) == 1


def test_scoped_vector_search_never_bypasses_permissions(fake_store):
    hits = store.vector_search_in_docs(_unit([1, 0, 0]), k=10, doc_ids=["A"],
                                       allowed_tags=["public"])
    assert "A::2" not in {h["chunk_id"] for h in hits}


def test_several_documents_use_an_in_filter(fake_store):
    hits = store.vector_search_in_docs(_unit([1, 0, 0]), k=10, doc_ids=["A", "B"],
                                       allowed_tags=EVERYONE)
    assert {"doc_id": {"$in": ["A", "B"]}} in fake_store.last_where["$and"]
    assert {h["meta"]["doc_id"] for h in hits} == {"A", "B"}


def _fake_bm25(monkeypatch, rows):
    """Install a tiny BM25 index. rows: (text, doc_id, tags)."""
    from rank_bm25 import BM25Okapi

    payload = {
        "index": BM25Okapi([t.split() for t, _, _ in rows]),
        "meta": [{"chunk_id": f"{d}::{i}", "text": t,
                  "meta": {"doc_id": d, "access_tags": ",".join(tags)}}
                 for i, (t, d, tags) in enumerate(rows)],
    }
    monkeypatch.setattr(store, "_bm25_cache", payload)
    monkeypatch.setattr(store.settings, "index_dir", str(Path(__file__).parent))  # any existing dir
    monkeypatch.setattr(store, "BM25_FILE", Path(__file__).name)                  # "exists" check passes


def test_scoped_bm25_stays_inside_the_document(monkeypatch):
    _fake_bm25(monkeypatch, [("governing law delaware", "A", ["public"]),
                             ("notices addresses", "A", ["public"]),
                             ("governing law new york", "B", ["public"])])
    unscoped = store.bm25_search("governing law", k=5, allowed_tags=["public"])
    scoped = store.bm25_search("governing law", k=5, doc_ids=["A"], allowed_tags=["public"])
    assert {r["meta"]["doc_id"] for r in unscoped} == {"A", "B"}
    assert {r["meta"]["doc_id"] for r in scoped} == {"A"}


def test_search_routes_doc_ids_to_both_halves(monkeypatch):
    seen = {}

    def fake_scoped(vector, k, doc_ids, *, allowed_tags):
        seen["vector"] = doc_ids
        return []

    def fake_bm25(query, k, doc_ids=None, *, allowed_tags):
        seen["bm25"] = doc_ids
        return []

    monkeypatch.setattr(search_mod, "embed_query", lambda q: [1.0, 0.0, 0.0])
    monkeypatch.setattr(store, "vector_search_in_docs", fake_scoped)
    monkeypatch.setattr(store, "bm25_search", fake_bm25)
    search_mod.search("which law governs", doc_ids=["A"], allowed_tags=PUBLIC)
    assert seen == {"vector": ["A"], "bm25": ["A"]}


# ------------------------------------------------- stage 1: which document?
def _row(doc, score, cid=None):
    return {"chunk_id": cid or f"{doc}::{score}", "fused_score": score,
            "meta": {"doc_id": doc}, "text": ""}


def test_many_modest_votes_beat_one_loud_lookalike():
    # B has the single best chunk (a lookalike clause); A matches on three chunks
    pool = [_row("B", 0.030), _row("A", 0.016, "A1"), _row("A", 0.016, "A2"),
            _row("A", 0.016, "A3"), _row("C", 0.012)]
    assert search_mod.identify_docs(pool, max_docs=1) == ["A"]


def test_identify_keeps_at_most_n_documents_in_vote_order():
    pool = [_row("A", 0.05), _row("B", 0.04), _row("C", 0.03), _row("D", 0.02)]
    assert search_mod.identify_docs(pool, max_docs=3) == ["A", "B", "C"]


def test_identify_with_nothing_to_vote_on():
    assert search_mod.identify_docs([], max_docs=3) == []


def _wire(monkeypatch, pool_rows):
    """Fake both stores; record what each store call was asked for.

    seen["tags"] lists (call name, allowed_tags) for every store call, so a
    test can check that no path searched without the user's tags.
    """
    seen = {"unscoped_vector_calls": 0, "tags": []}

    def fake_vector(vector, k, *, allowed_tags):
        seen["unscoped_vector_calls"] += 1
        seen["tags"].append(("vector", allowed_tags))
        return pool_rows

    def fake_scoped(vector, k, doc_ids, *, allowed_tags):
        seen["scoped_to"] = doc_ids
        seen["tags"].append(("scoped", allowed_tags))
        return []

    def fake_bm25(query, k, doc_ids=None, *, allowed_tags):
        seen["tags"].append(("bm25", allowed_tags))
        return []

    monkeypatch.setattr(search_mod, "embed_query", lambda q: [1.0, 0.0, 0.0])
    monkeypatch.setattr(store, "vector_search", fake_vector)
    monkeypatch.setattr(store, "vector_search_in_docs", fake_scoped)
    monkeypatch.setattr(store, "bm25_search", fake_bm25)
    return seen



def test_auto_scope_searches_inside_the_documents_it_picked(monkeypatch):
    pool = [{"chunk_id": c, "text": "", "meta": {"doc_id": d}}
            for c, d in [("B::0", "B"), ("A::0", "A"), ("A::1", "A"), ("A::2", "A")]]
    seen = _wire(monkeypatch, pool)
    trace = {}
    search_mod.search("governing law of A", auto_scope=True, use_rerank=False, trace=trace, allowed_tags=PUBLIC)
    assert seen["scoped_to"][0] == "A"
    assert trace["scope"] == seen["scoped_to"]


def test_explicit_doc_ids_skip_stage_one(monkeypatch):
    seen = _wire(monkeypatch, [])
    search_mod.search("q", doc_ids=["Z"], auto_scope=True, use_rerank=False, allowed_tags=PUBLIC)
    assert seen["unscoped_vector_calls"] == 0 and seen["scoped_to"] == ["Z"]


def test_auto_scope_off_means_one_unscoped_search(monkeypatch):
    seen = _wire(monkeypatch, [])
    search_mod.search("q", auto_scope=False, use_rerank=False, allowed_tags=PUBLIC)
    assert seen["unscoped_vector_calls"] == 1 and "scoped_to" not in seen


def test_vote_tally_reports_votes_and_chunk_counts():
    pool = [_row("B", 0.030), _row("A", 0.016, "A1"), _row("A", 0.016, "A2"),
            _row("A", 0.016, "A3")]
    ranking = search_mod.rank_docs(pool)
    assert [(d, n) for d, _, n in ranking] == [("A", 3), ("B", 1)]
    assert ranking[0][1] == pytest.approx(0.048)


def test_trace_records_the_vote_and_never_changes_results(monkeypatch):
    pool = [{"chunk_id": c, "text": "", "meta": {"doc_id": d}}
            for c, d in [("A::0", "A"), ("A::1", "A"), ("B::0", "B")]]
    _wire(monkeypatch, pool)
    trace = {}
    with_trace = search_mod.search("q", auto_scope=True, use_rerank=False, trace=trace, allowed_tags=PUBLIC)
    without = search_mod.search("q", auto_scope=True, use_rerank=False, allowed_tags=PUBLIC)
    assert with_trace == without
    assert [d for d, _, _ in trace["ranking"]] == ["A", "B"]
    assert {"embed_ms", "stage1_ms", "retrieve_ms"} <= set(trace)


# ----------------------------------------- stage 1: long contracts vs short ones
def test_norm_vote_lets_a_short_document_beat_a_long_one():
    # BIG: 9 weak chunks out of 144. SHORT: 2 strong chunks out of its 4.
    pool = [_row("BIG", 0.012, f"BIG{i}") for i in range(9)] + \
           [_row("SHORT", 0.030, "S1"), _row("SHORT", 0.025, "S2")]
    sizes = {"BIG": 144, "SHORT": 4}
    assert search_mod.rank_docs(pool)[0][0] == "BIG"              # sum: length wins
    assert search_mod.rank_docs(pool, sizes)[0][0] == "SHORT"     # norm: relevance wins


def test_norm_vote_keeps_chunk_counts_honest():
    pool = [_row("A", 0.02, "A1"), _row("A", 0.02, "A2")]
    (doc, votes, n), = search_mod.rank_docs(pool, {"A": 4})
    assert (doc, n) == ("A", 2) and votes == pytest.approx(0.04 / 2)


def test_doc_sizes_counts_chunks_per_document(monkeypatch):
    meta = [{"meta": {"doc_id": d}} for d in ["A", "A", "A", "B"]]
    monkeypatch.setattr(store, "_bm25_cache", {"meta": meta})
    monkeypatch.setattr(store, "_doc_sizes", None)
    assert store.doc_sizes() == {"A": 3, "B": 1}


def test_scope_vote_setting_switches_the_vote(monkeypatch):
    pool = [{"chunk_id": f"BIG::{i}", "text": "", "meta": {"doc_id": "BIG"}} for i in range(6)] + \
           [{"chunk_id": "S::0", "text": "", "meta": {"doc_id": "S"}}]
    _wire(monkeypatch, pool)
    monkeypatch.setattr(store, "doc_sizes", lambda: {"BIG": 400, "S": 1})
    monkeypatch.setattr(search_mod.settings, "scope_docs", 1)
    for vote, winner in [("sum", "BIG"), ("norm", "S")]:
        monkeypatch.setattr(search_mod.settings, "scope_vote", vote)
        trace = {}
        search_mod.search("q", auto_scope=True, use_rerank=False, trace=trace, allowed_tags=PUBLIC)
        assert trace["scope"] == [winner], vote


# ------------------------------------- permissions reach every search path
def test_every_store_call_gets_the_users_tags(monkeypatch):
    # auto-scope on: stage-1 vector + stage-1 bm25 + scoped vector + bm25
    pool = [{"chunk_id": "A::0", "text": "", "meta": {"doc_id": "A"}}]
    seen = _wire(monkeypatch, pool)
    search_mod.search("q", auto_scope=True, use_rerank=False, allowed_tags=["hr"])
    assert sorted(name for name, _ in seen["tags"]) == ["bm25", "bm25", "scoped", "vector"]
    assert all(tags == ["hr"] for _, tags in seen["tags"])


def test_unscoped_search_passes_tags_to_both_halves(monkeypatch):
    seen = _wire(monkeypatch, [])
    search_mod.search("q", auto_scope=False, use_rerank=False, allowed_tags=["board"])
    assert sorted(seen["tags"]) == [("bm25", ["board"]), ("vector", ["board"])]


def test_no_tags_means_no_search_at_all(monkeypatch):
    seen = _wire(monkeypatch, [])
    assert search_mod.search("q", auto_scope=True, allowed_tags=[]) == []
    assert seen["tags"] == []


def test_search_without_tags_is_an_error(monkeypatch):
    _wire(monkeypatch, [])
    with pytest.raises(TypeError):
        search_mod.search("q")
