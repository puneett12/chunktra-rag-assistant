"""The audit log: every question leaves a record, and never restricted text."""

import json
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import audit, main
from app.config import settings
from app.generation import answer as answer_mod
from app.generation import llm
from app.retrieval import store

RESULT = {"answer": "The payment is 9,750.", "grounded": True,
          "sources": [{"source_path": "/data/raw/hr-pay.txt", "excerpt": "SECRET 9,750",
                       "title": "t", "n": 1, "page": 1, "section": "1", "rerank_score": 1,
                       "found_by": ["vector"]}] * 2}


def _lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_ask_is_logged_without_the_text(monkeypatch, audit_file):
    monkeypatch.setattr(main, "answer_question", lambda q, **k: RESULT)
    r = TestClient(main.app).post("/ask", json={"question": "retention?"}, headers={"X-User": "hr"})
    assert r.json()["answer"] == RESULT["answer"]
    entry, = _lines(audit_file)
    assert entry.pop("time").endswith("+00:00")
    assert entry == {"user": "hr", "action": "ask", "question": "retention?",
                     "documents": ["hr-pay.txt"], "answered": True}
    assert "9,750" not in audit_file.read_text()


def test_search_is_logged(monkeypatch, audit_file):
    hits = [{"text": "SECRET", "meta": {"source_path": "/data/raw/a.pdf"}}]
    monkeypatch.setattr(main, "search", lambda q, **k: hits)
    TestClient(main.app).post("/search", json={"query": "fees"})
    entry, = _lines(audit_file)
    assert (entry["user"], entry["action"], entry["documents"], entry["answered"]) == (
        "guest", "search", ["a.pdf"], None)
    assert "SECRET" not in audit_file.read_text()


def test_refusals_are_logged_as_unanswered(audit_file):
    audit.record_answer("guest", "q?", {"answer": "no", "sources": [], "grounded": False})
    assert _lines(audit_file)[0]["answered"] is False


def test_interface_logs_the_chosen_user(monkeypatch, audit_file):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(store, "stats", lambda: {"chunks_indexed": 5, "keyword_index": True})
    monkeypatch.setattr(llm, "health", lambda: {"ok": True})
    monkeypatch.setattr(answer_mod, "answer_question", lambda q, **k: RESULT)
    ui = Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py"
    at = AppTest.from_file(str(ui), default_timeout=20).run()
    at.selectbox[0].select("hr").run()
    at.text_input[0].set_value("retention?").run()
    assert not at.exception
    entry, = _lines(audit_file)
    assert (entry["user"], entry["question"]) == ("hr", "retention?")


def test_entries_are_added_and_cannot_be_forged(audit_file):
    audit.record("guest", "ask", 'x"\n{"user": "admin"}\r\nend', [])
    audit.record("hr", "ask", "second", [])
    first, second = _lines(audit_file)
    assert first["user"] == "guest" and second["user"] == "hr"


def test_only_the_owner_can_read_the_file(audit_file):
    audit.record("guest", "ask", "q", [])
    assert stat.S_IMODE(audit_file.stat().st_mode) == 0o600


def test_no_record_means_no_answer(monkeypatch, tmp_path):
    blocked = tmp_path / "a-file"
    blocked.write_text("")
    monkeypatch.setattr(settings, "audit_file", str(blocked / "audit.jsonl"))
    monkeypatch.setattr(main, "answer_question", lambda q, **k: RESULT)
    monkeypatch.setattr(main, "search", lambda q, **k: [])
    client = TestClient(main.app)
    for path, body in [("/ask", {"question": "retention?"}), ("/search", {"query": "fees"})]:
        with pytest.raises(OSError):
            client.post(path, json=body)
