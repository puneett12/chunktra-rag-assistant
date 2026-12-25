"""When something breaks, say what and how to fix it, and never pass it off as an answer."""

import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import errors, health, main
from app.config import settings
from app.generation import answer, llm
from app.ingestion.access import PUBLIC_TAGS
from app.retrieval import search as search_mod
from app.retrieval import store
from test_agent_review import GUEST, world  # noqa: F401
from test_permissions import index  # noqa: F401

SECRET = "the board offers 41.5M"


def _api():
    return TestClient(main.app, raise_server_exceptions=False)


def _reply(monkeypatch, status=200, **kwargs):
    """Ollama answers every request like this."""
    def send(url, **_):
        return httpx.Response(status, request=httpx.Request("POST", url), **kwargs)
    monkeypatch.setattr(httpx, "post", send)
    monkeypatch.setattr(httpx, "get", send)


def _broken(monkeypatch, exc):
    def send(*_, **__):
        raise exc
    monkeypatch.setattr(httpx, "post", send)
    monkeypatch.setattr(httpx, "get", send)


@pytest.fixture
def empty(monkeypatch, tmp_path):
    """A real, empty index folder."""
    monkeypatch.setattr(settings, "index_dir", str(tmp_path / "index"))
    monkeypatch.setattr(store, "_vector_cache", None)
    monkeypatch.setattr(store, "_bm25_cache", None)
    monkeypatch.setattr(search_mod, "embed_query", lambda q: [1.0, 0.0])

    class Nothing:
        def get(self, **_):
            return {"ids": [], "embeddings": [], "documents": [], "metadatas": []}

        def count(self):
            return 0
    monkeypatch.setattr(store, "collection", Nothing)


# --- the index ---------------------------------------------------------------

def test_an_empty_index_is_not_reported_as_no_answer(empty):
    with pytest.raises(store.IndexMissing, match="make ingest"):
        answer.answer_question("What is the notice period?", allowed_tags=PUBLIC_TAGS)
    assert store._vector_cache is None      # so the first ingest is noticed


@pytest.mark.parametrize("path, body", [("/ask", {"question": "What is it?"}),
                                        ("/search", {"query": "notice"}),
                                        ("/reviews", {"document_id": "x"})])
def test_the_api_says_the_index_is_missing(empty, path, body):
    r = _api().post(path, json=body)
    assert r.status_code == 503 and "make ingest" in r.json()["detail"]


def test_a_missing_keyword_index_is_not_ignored(index, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "_bm25_cache", None)
    monkeypatch.setattr(settings, "index_dir", "no/such/folder")
    with pytest.raises(store.IndexMissing, match="keyword"):
        store.bm25_search("notice", 5, allowed_tags=PUBLIC_TAGS)


def test_an_index_with_only_hidden_documents_gives_no_hint(index):  # noqa: F811
    result = answer.answer_question("Anything?", allowed_tags=["nobody"])
    assert result["answer"] == answer.REFUSAL and result["sources"] == []


# --- the LLM -----------------------------------------------------------------

@pytest.mark.parametrize("status, kwargs, says", [
    (404, {}, "ollama pull"),
    (500, {}, "error 500"),
    (200, {"text": "<html>"}, "could not be read"),
    (200, {"json": {"error": "x"}}, "could not be read"),
    (200, {"json": {"message": None}}, "could not be read"),
    (200, {"json": ["x"]}, "could not be read"),
])
def test_a_bad_reply_from_ollama_is_explained(monkeypatch, status, kwargs, says):
    _reply(monkeypatch, status, **kwargs)
    with pytest.raises(llm.LLMUnavailable, match=says):
        llm.complete("s", "u")


@pytest.mark.parametrize("exc, says", [
    (httpx.ConnectError("x"), "ollama serve"),
    (httpx.ReadTimeout("x"), "longer than"),
    (httpx.RemoteProtocolError("x"), "could not be read"),
])
def test_a_failed_connection_is_explained(monkeypatch, exc, says):
    _broken(monkeypatch, exc)
    with pytest.raises(llm.LLMUnavailable, match=says):
        llm.complete("s", "u")


HIT = {"chunk_id": "a", "text": "Ninety days.", "found_by": ["vector"], "meta": {
    "doc_id": "a", "title": "A", "page": 1, "section": "1", "source_path": "a.txt"}}


def test_ask_is_a_503_with_the_passages_when_the_llm_is_down(monkeypatch, audit_file):
    monkeypatch.setattr(answer, "search", lambda *a, **k: [dict(HIT)])
    _broken(monkeypatch, httpx.ConnectError("x"))
    r = _api().post("/ask", json={"question": "How much notice?"})
    assert r.status_code == 503 and "ollama serve" in r.json()["detail"]
    assert [s["title"] for s in r.json()["sources"]] == ["A"]
    assert "a.txt" in audit_file.read_text()        # passages were shown, so it is logged


def test_a_blank_reply_is_an_error_not_an_answer(monkeypatch):
    monkeypatch.setattr(answer, "search", lambda *a, **k: [dict(HIT)])
    _reply(monkeypatch, json={"message": {"content": " \n"}})
    result = answer.answer_question("How much notice?", allowed_tags=PUBLIC_TAGS)
    assert result["answer"] is None and not result["grounded"] and "empty reply" in result["error"]


# --- anything else -----------------------------------------------------------

def test_a_surprise_gives_a_reference_and_keeps_the_details_private(monkeypatch, error_file):
    def boom(*a, **k):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(main, "search", boom)
    r = _api().post("/search", json={"query": "notice"})
    assert r.status_code == 500 and SECRET not in r.text and "Traceback" not in r.text
    ref = re.search(r"reference (\w{8})", r.json()["detail"])[1]
    log = error_file.read_text()
    assert ref in log and SECRET in log and "Traceback" in log
    assert error_file.stat().st_mode & 0o777 == 0o600


def test_errors_are_added_and_a_full_log_starts_again(monkeypatch, error_file):
    first, second = errors.report(ValueError("one")), errors.report(ValueError("two"))
    assert first != second
    assert "one" in error_file.read_text() and "two" in error_file.read_text()
    monkeypatch.setattr(errors, "MAX_LOG", 10)
    errors.report(ValueError("three"))
    assert "one" not in error_file.read_text() and "three" in error_file.read_text()
    assert "one" in Path(f"{error_file}.1").read_text()


def test_a_log_that_cannot_be_written_does_not_hide_the_error(monkeypatch, tmp_path):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(settings, "error_file", str(tmp_path / "file" / "errors.log"))
    assert "reference" in errors.report(ValueError("x"))


# --- the health check --------------------------------------------------------

GOOD = {"chunks_indexed": 5, "keyword_index": True}


@pytest.mark.parametrize("stats, models, problems", [
    (GOOD, [settings.llm_model], []),
    (GOOD, ["other:7b"], ["ollama pull"]),
    ({"chunks_indexed": 0, "keyword_index": True}, [settings.llm_model], ["make ingest"]),
    ({"chunks_indexed": 5, "keyword_index": False}, [settings.llm_model], ["keyword"]),
    ({}, [], ["make ingest", "ollama pull"]),
])
def test_health_lists_what_to_fix(monkeypatch, stats, models, problems):
    monkeypatch.setattr(store, "stats", lambda: stats)
    _reply(monkeypatch, json={"models": [{"name": m} for m in models]})
    r = _api().get("/health")
    assert r.status_code == (503 if problems else 200) and r.json()["ready"] is not bool(problems)
    assert len(r.json()["problems"]) == len(problems)
    assert all(want in got for want, got in zip(problems, r.json()["problems"]))


def test_health_when_ollama_is_off_or_not_ollama(monkeypatch):
    monkeypatch.setattr(store, "stats", lambda: GOOD)
    _broken(monkeypatch, httpx.ConnectError("x"))
    assert "ollama serve" in health.check()["problems"][0]
    _reply(monkeypatch, 500, json={"models": []})
    assert "ollama serve" in health.check()["problems"][0]


def test_a_model_without_a_tag_means_latest(monkeypatch):
    monkeypatch.setattr(settings, "llm_model", "mistral")
    _reply(monkeypatch, json={"models": [{"name": "mistral:latest"}]})
    assert llm.health()["ok"]


def test_stats_knows_whether_the_keyword_index_is_there(empty):
    assert store.stats()["keyword_index"] is False
    settings.index_path.mkdir(parents=True)
    (settings.index_path / store.BM25_FILE).write_bytes(b"x")
    assert store.stats()["keyword_index"] is True


# --- the page ----------------------------------------------------------------

def _page(monkeypatch, ask=None):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(llm, "health", lambda: {"ok": True})
    if ask:
        monkeypatch.setattr(answer, "answer_question", ask)
    ui = Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py"
    return AppTest.from_file(str(ui), default_timeout=20).run()


def test_the_page_explains_a_missing_index(empty, monkeypatch):
    at = _page(monkeypatch)
    assert "make ingest" in at.sidebar.error[0].value and not at.sidebar.success
    at.text_input[0].set_value("How much notice?").run()
    assert not at.exception and "make ingest" in at.main.error[0].value
    at.sidebar.radio[0].set_value("Renewal review").run()
    assert not at.exception and "make ingest" in at.main.error[0].value


def test_the_page_shows_a_reference_not_a_raw_error(monkeypatch, error_file):
    def boom(*a, **k):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(store, "stats", lambda: GOOD)
    at = _page(monkeypatch, boom)
    assert at.sidebar.success[0].value == "Ready"
    at.text_input[0].set_value("How much notice?").run()
    assert not at.exception
    assert "reference" in at.main.error[0].value and SECRET not in at.main.error[0].value
    assert SECRET in error_file.read_text()
