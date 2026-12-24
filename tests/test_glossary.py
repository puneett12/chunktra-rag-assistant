"""The glossary: when it adds a contract term, and when it must not."""

import pytest

from app.config import settings
from app.retrieval import search as search_mod
from app.retrieval import store
from app.retrieval.glossary import Entry, GlossaryError, expand, load_glossary, terms_for

REAL = load_glossary(settings.glossary_path)


@pytest.mark.parametrize("question, terms", [
    ("Is liability capped under the X agreement?", ["limitation of liability"]),
    ("What is the maximum anyone can be liable for?", ["limitation of liability"]),
    ("Can we CANCEL the X agreement?", ["termination"]),
    ("Can we get  out of\nthe X agreement?", ["termination"]),
    ("Can we hand over the X agreement to a buyer?", ["assignment"]),
    ("Does the X agreement roll over?", ["automatic renewal", "renewal term"]),
    ("Who can inspect our records?", ["audit rights"]),
])
def test_everyday_wording_gains_the_contract_term(question, terms):
    assert terms_for(question, REAL) == terms


@pytest.mark.parametrize("question", [
    "What is the annual price increase cap after the ABC Company amendment?",
    "What is the maximum annual price escalation our procurement policy allows?",
    "Is there a capital commitment and any liability?",
    "How long are records kept?",
    "Which state's law governs the X agreement?",
])
def test_unrelated_questions_are_left_alone(question):
    assert terms_for(question, REAL) == []


def test_a_term_already_in_the_question_is_not_repeated():
    assert terms_for("Does the limitation of liability act as a cap on liability?", REAL) == []


def test_two_entries_can_apply_without_repeating_a_term():
    entries = (Entry(("cancel",), ("termination",)), Entry(("walk away",), ("termination", "exit")))
    assert terms_for("cancel or walk away", entries) == ["termination", "exit"]


def test_expand_keeps_the_question_and_adds_to_it():
    assert expand("Is it capped?", ["a", "b"]) == "Is it capped? (a, b)"
    assert expand("Is it capped?", []) == "Is it capped?"


@pytest.mark.parametrize("text", [
    "entries: [", "", "entry: []", "entries: [cap]",
    "entries: [{phrases: [cap]}]", "entries: [{adds: [x]}]",
    "entries: [{phrases: [], adds: [x]}]", "entries: [{phrases: cap, adds: [x]}]",
    "entries: [{phrases: [' '], adds: [x]}]",
    "entries: [{phrases: [cap], adds: [x], requires: []}]",
    "entries: [{phrases: [cap], adds: [x], require: [liability]}]",
])
def test_malformed_glossary_is_an_error(tmp_path, text):
    path = tmp_path / "glossary.yaml"
    path.write_text(text)
    with pytest.raises(GlossaryError):
        load_glossary(path)


def test_missing_glossary_is_an_error(tmp_path):
    with pytest.raises(GlossaryError):
        load_glossary(tmp_path / "nope.yaml")


@pytest.fixture
def asked(monkeypatch):
    """Which query text did each part of search receive?"""
    seen = {}
    row = {"chunk_id": "A::0", "text": "t", "meta": {"doc_id": "A"}}
    monkeypatch.setattr(search_mod, "embed_query", lambda q: seen.update(vector=q) or [1.0])
    monkeypatch.setattr(store, "vector_search", lambda *a, **k: [dict(row)])
    monkeypatch.setattr(store, "bm25_search", lambda q, *a, **k: seen.update(keyword=q) or [])
    monkeypatch.setattr(search_mod, "rerank", lambda q, p: seen.update(rerank=q) or [1.0] * len(p))
    return seen


Q = "Is liability capped?"


def test_every_search_step_gets_the_added_term(asked, monkeypatch):
    monkeypatch.setattr(settings, "glossary", True)
    trace = {}
    search_mod.search(Q, allowed_tags=["public"], trace=trace)
    want = f"{Q} (limitation of liability)"
    assert asked == {"vector": want, "keyword": want, "rerank": want}
    assert trace["added_terms"] == ["limitation of liability"]


def test_off_means_the_question_is_untouched(asked, monkeypatch):
    monkeypatch.setattr(settings, "glossary", False)
    monkeypatch.setattr(settings, "glossary_file", "does/not/exist.yaml")
    search_mod.search(Q, allowed_tags=["public"])
    assert asked == {"vector": Q, "keyword": Q, "rerank": Q}


def test_off_by_default():
    assert type(settings).model_fields["glossary"].default is False
