"""The agent's tools: read-only, locked to one user, and honest about gaps."""

import json
import os

import pytest
from langchain_core.messages import ToolCall

from app.agent import tools as tools_mod
from app.agent.tools import build_tools, section_text
from app.ingestion.access import UNLABELLED
from app.ingestion.chunk import chunk_document
from app.ingestion.parse import ParsedDoc
from app.retrieval import search as search_mod
from app.retrieval import store
from app.users import User
from fakes import FakeCollection, unit

GUEST = User("guest", "Guest", ("public",))
BOARD = User("board", "Board", ("public", "board"))

CONTRACT = """SUPPLY AGREEMENT

CONTENTS
12.3 Renewal
13. Law

12. TERM

12.1 Term. The term is three years
and 12 months of support, ending 14 February 2027.

12.3 Renewal. It renews for one year unless
12 weeks notice is given.

12.30 Decoy. Not section 12.3.

13. LAW

13.1 Delaware law governs.
"""
MINUTES = "1. KESTREL\n\n1.1 The board approved Project Kestrel."


@pytest.fixture
def index(monkeypatch, tmp_path):
    col = FakeCollection()
    monkeypatch.setattr(store, "collection", lambda: col)
    monkeypatch.setattr(store.settings, "index_dir", str(tmp_path))
    for cache in ("_vector_cache", "_bm25_cache", "_doc_sizes"):
        monkeypatch.setattr(store, cache, None)
    chunks = []
    for doc_id, text, tag in [("acme-supply", CONTRACT, "public"), ("board-minutes", MINUTES, "board"),
                              ("stray", MINUTES, UNLABELLED)]:
        doc = ParsedDoc(doc_id=doc_id, title=doc_id.replace("-", " "), text=text,
                        source_path=f"/data/raw/{doc_id}.txt")
        chunks += chunk_document(doc, size=120, overlap=30, access_tags=[tag])
    store.add_chunks(chunks, [unit([1, i / 100]) for i in range(len(chunks))])
    store.build_bm25(chunks)
    monkeypatch.setattr(search_mod, "embed_query", lambda q: unit([1, 0]))
    monkeypatch.setattr(search_mod, "rerank", lambda q, ps: [float("Kestrel" in p) for p in ps])
    return col


def _call(user, name, **args):
    tool = next(t for t in build_tools(user) if t.name == name)
    msg = tool.invoke(ToolCall(name=name, args=args, id="1", type="tool_call"))
    return msg.content, msg.artifact


def _log(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# --- what the model is offered -----------------------------------------------

def test_the_only_tools_are_the_three_that_read():
    assert [t.name for t in build_tools(GUEST)] == [
        "list_documents", "search_documents", "read_section"]


def test_the_model_cannot_pass_a_user_or_tags():
    assert {t.name: set(t.args) for t in build_tools(GUEST)} == {
        "list_documents": {"name_contains"},
        "search_documents": {"query", "document_id"},
        "read_section": {"document_id", "section"}}


def test_hosted_tracing_is_off():
    assert os.environ["LANGSMITH_TRACING"] == os.environ["LANGCHAIN_TRACING_V2"] == "false"


# --- permissions -------------------------------------------------------------

def test_guest_never_reaches_a_hidden_document(index):
    shown = [_call(GUEST, "list_documents"), _call(GUEST, "search_documents", query="Kestrel"),
             _call(GUEST, "search_documents", query="Kestrel", document_id="board-minutes"),
             _call(GUEST, "read_section", document_id="board-minutes", section="1.1")]
    for text, artifact in shown:
        assert "approved" not in f"{text} {artifact}" and "stray" not in text
    assert "board-minutes" not in shown[0][0]


def test_hidden_and_missing_documents_read_the_same(index):
    for name, extra in [("read_section", {"section": "1"}), ("search_documents", {"query": "x"})]:
        hidden, _ = _call(GUEST, name, document_id="board-minutes", **extra)
        missing, _ = _call(GUEST, name, document_id="no-such-file", **extra)
        assert hidden.replace("board-minutes", "X") == missing.replace("no-such-file", "X")
        assert hidden.startswith("No document with the id")


def test_board_member_reaches_the_minutes_but_not_unlabelled_files(index):
    assert _call(BOARD, "list_documents")[0].splitlines() == ["id: acme-supply", "id: board-minutes"]
    assert "Kestrel" in _call(BOARD, "read_section", document_id="board-minutes", section="1.1")[0]
    text, passages = _call(BOARD, "search_documents", query="Kestrel")
    assert "Kestrel" in text and "stray" not in {p["doc_id"] for p in passages}


def test_store_helpers_hide_documents_too(index):
    assert store.document_text("board-minutes", allowed_tags=["public"]) == ""
    assert store.visible_documents(allowed_tags=[]) == {}
    with pytest.raises(KeyError):
        store.source_path("board-minutes", allowed_tags=["public"])


# --- behaviour ---------------------------------------------------------------

def test_list_filters_by_every_word_and_is_capped(index, monkeypatch):
    assert _call(GUEST, "list_documents", name_contains="SUPPLY acme")[0] == "id: acme-supply"
    assert "No document name" in _call(GUEST, "list_documents", name_contains="acme rocket")[0]
    monkeypatch.setattr(store, "visible_documents",
                        lambda *, allowed_tags: {f"d{i:02}": "t" for i in range(25)})
    lines = _call(GUEST, "list_documents")[0].splitlines()
    assert len(lines) == 21 and "5 more" in lines[-1]


def test_search_can_stay_inside_one_document(index):
    _, passages = _call(BOARD, "search_documents", query="term notice", document_id="acme-supply")
    assert passages and {p["doc_id"] for p in passages} == {"acme-supply"}


def test_the_document_is_rebuilt_without_repeats(index):
    squash = lambda t: " ".join(t.split())  # noqa: E731
    assert len(store._visible_chunks("acme-supply", ["public"])) > 2
    assert squash(store.document_text("acme-supply", allowed_tags=["public"])) == squash(CONTRACT)


def test_read_section_returns_the_whole_clause_and_only_it(index):
    text, passages = _call(GUEST, "read_section", document_id="acme-supply", section="12.3.")
    assert text.startswith("[acme-supply, section 12.3]\n12.3 Renewal.")
    assert "12 weeks notice is given." in text and "Decoy" not in text
    assert passages[0]["doc_id"] == "acme-supply" and "12 weeks" in passages[0]["text"]


def test_a_whole_section_includes_its_clauses_and_stops_at_the_next():
    body = section_text(CONTRACT, "12")
    assert body.startswith("12. TERM") and "12.3 Renewal. It renews" in body
    assert "Delaware" not in body
    assert section_text(CONTRACT, "13").endswith("Delaware law governs.")
    assert section_text(CONTRACT, "99") is None


def test_a_number_that_starts_a_line_does_not_end_the_clause():
    text = "11. FEES\n\n11.1 Pay within\n12 months of delivery.\n\n12. TERM\n"
    assert section_text(text, "11.1").endswith("12 months of delivery.")


def test_long_sections_are_cut_and_say_so(index, monkeypatch):
    monkeypatch.setattr(tools_mod, "MAX_SECTION", 40)
    text, passages = _call(GUEST, "read_section", document_id="acme-supply", section="12")
    assert "cut here" in text and len(passages[0]["text"]) == 40


@pytest.mark.parametrize("section", ["", "twelve", "12.3; drop", ".*"])
def test_a_section_must_be_a_number(index, section):
    assert "must be a number" in _call(GUEST, "read_section", document_id="acme-supply",
                                       section=section)[0]


def test_everything_the_agent_reads_is_logged(index, audit_file):
    _call(BOARD, "search_documents", query="Kestrel", document_id="board-minutes")
    _call(BOARD, "read_section", document_id="board-minutes", section="1.1")
    a, b = _log(audit_file)
    assert (a["user"], a["action"], a["documents"]) == ("board", "agent search", ["board-minutes.txt"])
    assert (b["user"], b["action"], b["documents"]) == ("board", "agent read", ["board-minutes.txt"])
    assert "approved" not in audit_file.read_text()
