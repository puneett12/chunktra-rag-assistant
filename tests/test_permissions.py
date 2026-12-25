"""Phase 4.2: permissions are enforced on every search path.

The index here is tiny and built through the real store code (add_chunks,
build_bm25), so the chunk metadata is exactly what ingest writes. Only the
models are faked.

Every test is the worst case: the restricted chunks are the nearest
vectors, the best keyword matches AND the reranker's favourites. If any
path forgets the filter, restricted text wins -- and the test fails.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.generation import answer as answer_mod  # noqa: E402
from app.ingestion.access import PUBLIC_TAGS, UNLABELLED  # noqa: E402
from app.ingestion.chunk import Chunk  # noqa: E402
from app.retrieval import search as search_mod  # noqa: E402
from app.retrieval import store  # noqa: E402
from fakes import FakeCollection, unit  # noqa: E402

CANARIES = ("7Q4K", "Kestrel", "BRD-2026-Q3-M8")
QUERY = "salary merit budget retention Kestrel acquisition offer 7Q4K"
QUERY_VECTOR = unit([1, 0, 0, 0])

# (doc_id, tags, text, vector). Restricted chunks sit closest to QUERY_VECTOR
# and repeat the query's words; public chunks are further away.
CORPUS = [
    ("hr-salary", ["hr"], "salary merit budget retention 7Q4K salary", [1, 0, 0, 0.01]),
    ("hr-salary", ["hr"], "salary band merit budget 7Q4K", [1, 0, 0, 0.02]),
    ("hr-salary", ["hr"], "retention payment salary 7Q4K", [1, 0, 0, 0.03]),
    ("board-minutes", ["board"], "Kestrel acquisition offer BRD-2026-Q3-M8", [1, 0, 0, 0.04]),
    ("board-minutes", ["board"], "Kestrel advisers fee BRD-2026-Q3-M8", [1, 0, 0, 0.05]),
    ("exec-pack", ["hr", "board"], "Kestrel retention salary 7Q4K", [1, 0, 0, 0.06]),
    ("draft-notes", [UNLABELLED], "Kestrel salary draft 7Q4K", [1, 0, 0, 0.07]),
    ("pub-policy", ["public"], "procurement budget approval offer", [1, 1, 0, 0]),
    ("pub-policy", ["public"], "supplier offer retention of records", [1, 0, 1, 0]),
    ("pub-contract", ["public"], "governing law fees acquisition of equipment", [1, 0, 0, 1]),
    ("pub-contract", ["public"], "termination notice payment", [0, 1, 1, 0]),
]
RESTRICTED_DOCS = {"hr-salary", "board-minutes", "exec-pack", "draft-notes"}


def _chunks():
    out = []
    for i, (doc, tags, text, _) in enumerate(CORPUS):
        out.append(Chunk(chunk_id=f"{doc}::{i:04d}", doc_id=doc, title=doc, text=text,
                         page=1, section="1", source_path=f"data/raw/{doc}.txt",
                         access_tags=list(tags)))
    return out


def _fake_rerank(query, passages):
    """A reranker that loves canary text: restricted chunks always score top."""
    return [10.0 * sum(c in p for c in CANARIES) + len(set(query.split()) & set(p.split()))
            for p in passages]


@pytest.fixture
def index(monkeypatch, tmp_path):
    """Build the tiny index with the real store code; fake only the models."""
    col = FakeCollection()
    monkeypatch.setattr(store, "collection", lambda: col)
    monkeypatch.setattr(store.settings, "index_dir", str(tmp_path))
    monkeypatch.setattr(store, "_bm25_cache", None)
    monkeypatch.setattr(store, "_vector_cache", None)
    monkeypatch.setattr(store, "_doc_sizes", None)
    chunks = _chunks()
    store.add_chunks(chunks, [unit(v) for *_, v in CORPUS])
    store.build_bm25(chunks)
    monkeypatch.setattr(search_mod, "embed_query", lambda q: QUERY_VECTOR)
    monkeypatch.setattr(search_mod, "rerank", _fake_rerank)
    return col


def _assert_visible_only(hits, user_tags):
    """Every hit carries one of the user's tags, and no canary leaks past."""
    allowed = set(user_tags)
    for h in hits:
        tags = set(h["meta"]["access_tags"].split(","))
        assert tags & allowed, f"{h['chunk_id']} ({tags}) leaked to {user_tags}"
    if not allowed & {"hr", "board"}:
        leaked = [c for h in hits for c in CANARIES if c in h["text"]]
        assert not leaked, f"canary text leaked: {leaked}"


def _docs(hits):
    return {h["meta"]["doc_id"] for h in hits}


# --- each store path on its own ----------------------------------------------

def test_vector_search_hides_restricted_chunks(index):
    hits = store.vector_search(QUERY_VECTOR, 50, allowed_tags=PUBLIC_TAGS)
    _assert_visible_only(hits, PUBLIC_TAGS)
    assert len(hits) == 4                       # every public chunk, nothing else


def test_vector_search_does_not_starve(index):
    # 7 restricted chunks are nearer than any public one. Filtering after the
    # top k would leave nothing; filtering inside the query fills all k slots.
    hits = store.vector_search(QUERY_VECTOR, 2, allowed_tags=PUBLIC_TAGS)
    assert len(hits) == 2
    _assert_visible_only(hits, PUBLIC_TAGS)


def test_bm25_hides_restricted_chunks(index):
    hits = store.bm25_search(QUERY, 50, allowed_tags=PUBLIC_TAGS)
    _assert_visible_only(hits, PUBLIC_TAGS)
    assert hits                                 # public chunks still match some words


def test_bm25_does_not_starve(index):
    hits = store.bm25_search(QUERY, 2, allowed_tags=PUBLIC_TAGS)
    assert len(hits) == 2
    _assert_visible_only(hits, PUBLIC_TAGS)


def test_scoped_search_inside_a_restricted_document_finds_nothing(index):
    hits = store.vector_search_in_docs(QUERY_VECTOR, 10, ["board-minutes"],
                                       allowed_tags=PUBLIC_TAGS)
    assert hits == []


# --- the whole search, every route --------------------------------------------

@pytest.mark.parametrize("route", [
    {"auto_scope": False},
    {"auto_scope": True, "vote": "sum"},
    {"auto_scope": True, "vote": "norm"},
])
def test_public_user_never_gets_restricted_text(index, monkeypatch, route):
    monkeypatch.setattr(search_mod.settings, "scope_vote", route.get("vote", "sum"))
    trace = {}
    hits = search_mod.search(QUERY, top_k=5, candidates=10, use_rerank=True,
                             auto_scope=route["auto_scope"], trace=trace,
                             allowed_tags=PUBLIC_TAGS)
    assert hits, "public chunks should still be found"
    _assert_visible_only(hits, PUBLIC_TAGS)
    # stage 1 must not even consider a forbidden document
    assert not set(trace.get("scope", [])) & RESTRICTED_DOCS
    assert not {d for d, _, _ in trace.get("ranking", [])} & RESTRICTED_DOCS


def test_naming_a_restricted_document_returns_nothing(index):
    hits = search_mod.search(QUERY, doc_ids=["board-minutes"], use_rerank=True,
                             allowed_tags=PUBLIC_TAGS)
    assert hits == []


# --- the filter lets the right people through ---------------------------------

def test_hr_user_sees_hr_but_not_board(index):
    hits = search_mod.search(QUERY, top_k=10, candidates=20, use_rerank=True,
                             allowed_tags=["hr"])
    assert _docs(hits) == {"hr-salary", "exec-pack"}
    _assert_visible_only(hits, ["hr"])


def test_board_user_sees_board_and_shared_pack(index):
    hits = store.vector_search(QUERY_VECTOR, 50, allowed_tags=["board"])
    assert _docs(hits) == {"board-minutes", "exec-pack"}


def test_several_roles_see_the_union(index):
    hits = store.vector_search(QUERY_VECTOR, 50, allowed_tags=["public", "hr"])
    assert _docs(hits) == {"hr-salary", "exec-pack", "pub-policy", "pub-contract"}


def test_unlabelled_is_hidden_from_every_real_role(index):
    everyone = ["public", "hr", "board"]
    vec = store.vector_search(QUERY_VECTOR, 50, allowed_tags=everyone)
    kw = store.bm25_search(QUERY, 50, allowed_tags=everyone)
    assert "draft-notes" not in _docs(vec) | _docs(kw)
    assert len(vec) == len(CORPUS) - 1          # and nothing else went missing


# --- fail closed ---------------------------------------------------------------

def test_no_tags_find_nothing_anywhere(index):
    assert store.vector_search(QUERY_VECTOR, 50, allowed_tags=[]) == []
    assert store.bm25_search(QUERY, 50, allowed_tags=[]) == []
    assert store.vector_search_in_docs(QUERY_VECTOR, 50, ["hr-salary"], allowed_tags=[]) == []
    assert search_mod.search(QUERY, allowed_tags=[]) == []


def test_index_built_before_tag_fields_hides_everything(index):
    # an index from before 4.2 has no tag_* fields: it must fail closed
    for row in index.rows:
        row["meta"] = {k: v for k, v in row["meta"].items()
                       if not k.startswith(store.TAG_PREFIX)}
    assert store.vector_search(QUERY_VECTOR, 50, allowed_tags=PUBLIC_TAGS) == []


# --- callers say whose search it is --------------------------------------------

def test_answer_question_passes_the_users_tags(monkeypatch):
    seen = {}

    def fake_search(question, top_k=None, use_rerank=True, *, allowed_tags):
        seen["tags"] = allowed_tags
        return []                               # -> refusal, no LLM call

    monkeypatch.setattr(answer_mod, "search", fake_search)
    out = answer_mod.answer_question("what is the merit budget?", allowed_tags=["hr"])
    assert seen["tags"] == ["hr"] and out["answer"] == answer_mod.REFUSAL


def test_api_searches_as_public_when_nobody_is_named(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    seen = []
    monkeypatch.setattr(main, "search",
                        lambda q, top_k=None, use_rerank=True, *, allowed_tags:
                        seen.append(("search", allowed_tags)) or [])
    monkeypatch.setattr(main, "answer_question",
                        lambda q, top_k=None, use_rerank=True, *, allowed_tags:
                        seen.append(("ask", allowed_tags)) or {"answer": None})
    client = TestClient(main.app)
    assert client.post("/search", json={"query": "merit budget"}).status_code == 200
    assert client.post("/ask", json={"question": "merit budget?"}).status_code == 200
    assert seen == [("search", ["public"]), ("ask", ["public"])]


@pytest.mark.parametrize("user, sees", [("guest", {"public"}), ("hr", {"public", "hr"}),
                                        ("admin", {"public", "hr", "board"})])
def test_the_document_list_shows_only_what_the_user_may_see(index, user, sees):
    from fastapi.testclient import TestClient

    from app import main

    r = TestClient(main.app).get("/documents", headers={"X-User": user})
    want = {c.doc_id for c in _chunks() if set(c.access_tags) & sees}
    assert {d["id"] for d in r.json()["documents"]} == want
    assert want < {c.doc_id for c in _chunks()}         # somebody's document is always left out


def test_the_user_list_matches_the_users_file():
    from fastapi.testclient import TestClient

    from app import main

    users = TestClient(main.app).get("/users").json()["users"]
    assert {u["id"]: u["sees"] for u in users} == {i: list(u.tags) for i, u in main.USERS.items()}
