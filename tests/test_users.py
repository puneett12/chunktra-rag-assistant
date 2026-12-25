"""Demo users: each request searches with that user's tags and no others."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.generation import answer as answer_mod
from app.generation import llm
from app.ingestion.access import load_rules
from app.retrieval import store
from app.users import UnknownUser, UsersConfigError, find_user, load_users

REAL = load_users(settings.users_path)
SEES = {"guest": ["public"], "hr": ["public", "hr"], "board": ["public", "board"],
        "admin": ["public", "hr", "board"]}


def test_the_real_users_see_what_they_should():
    assert {uid: list(u.tags) for uid, u in REAL.items()} == SEES


def test_every_granted_tag_is_used_by_an_access_rule():
    # a misspelt tag would silently hide documents from the user
    known = {t for rule in load_rules(settings.access_path) for t in rule.tags}
    assert {t for u in REAL.values() for t in u.tags} <= known


def test_nobody_named_is_the_guest_and_case_does_not_matter():
    assert find_user(REAL, None).id == "guest"
    assert find_user(REAL, " HR ").id == "hr"


@pytest.mark.parametrize("name", ["ceo", "", "public"])
def test_unknown_user_is_an_error_not_a_guest(name):
    with pytest.raises(UnknownUser):
        find_user(REAL, name)


G = "{id: guest, name: G, sees: [public]}"


@pytest.mark.parametrize("text", [
    "users: [", "", "user: []", "users: [guest]", "users: []",
    "users: [{id: hr, name: H, sees: [hr]}]",
    f"users: [{G}, {{id: Guest, name: G2, sees: [hr]}}]",
    f"users: [{G}, {{id: x, name: X, sees: [Unlabelled]}}]",
    f"users: [{G}, {{id: x, name: X, sees: []}}]",
    f"users: [{G}, {{id: x, name: X, sees: hr}}]",
    f"users: [{G}, {{id: x, name: X}}]",
    f"users: [{G}, {{id: ' ', name: X, sees: [hr]}}]",
    f"users: [{G}, {{id: x, sees: [hr]}}]",
])
def test_malformed_users_file_is_an_error(tmp_path, text):
    path = tmp_path / "users.yaml"
    path.write_text(text)
    with pytest.raises(UsersConfigError):
        load_users(path)


def test_missing_users_file_is_an_error(tmp_path):
    with pytest.raises(UsersConfigError):
        load_users(tmp_path / "nope.yaml")


# --- API ---------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "search", lambda q, **k: seen.append(k["allowed_tags"]) or [])
    monkeypatch.setattr(main, "answer_question",
                        lambda q, **k: seen.append(k["allowed_tags"]) or {"answer": None})
    return TestClient(main.app), seen


CALLS = [("/search", {"query": "budget"}), ("/ask", {"question": "budget?"})]


@pytest.mark.parametrize("path, body", CALLS)
@pytest.mark.parametrize("uid", SEES)
def test_api_searches_with_the_named_users_tags(api, path, body, uid):
    client, seen = api
    assert client.post(path, json=body, headers={"X-User": uid}).status_code == 200
    assert seen == [SEES[uid]]


@pytest.mark.parametrize("path, body", CALLS)
def test_api_rejects_an_unknown_user_without_searching(api, path, body):
    client, seen = api
    assert client.post(path, json=body, headers={"X-User": "ceo"}).status_code == 401
    assert seen == []


# --- interface ---------------------------------------------------------------

def test_picker_starts_as_guest_and_switches_user(monkeypatch):
    from streamlit.testing.v1 import AppTest

    seen = []
    monkeypatch.setattr(store, "stats", lambda: {"chunks_indexed": 5, "keyword_index": True})
    monkeypatch.setattr(llm, "health", lambda: {"ok": True})
    monkeypatch.setattr(answer_mod, "answer_question", lambda q, **k: seen.append(k["allowed_tags"])
                        or {"answer": "x", "sources": [], "grounded": True})
    ui = Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py"
    at = AppTest.from_file(str(ui), default_timeout=20).run()
    at.text_input[0].set_value("budget?").run()
    at.selectbox[0].select("board").run()
    assert not at.exception
    assert seen == [["public"], ["public", "board"]]
