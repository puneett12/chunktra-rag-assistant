"""Renewal reviews through the API and the page: background runs, one at a time."""

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import review as R
from app.agent.progress import Turn
from app.config import settings
from app.generation import llm
from app.retrieval import store
from test_agent_review import APPROVE, BOARD, GUEST, HR, TODAY, world  # noqa: F401

DOC = "acme-supply"


def _until(check, seconds=5):
    end = time.time() + seconds
    while not check():
        assert time.time() < end, "took too long"
        time.sleep(0.01)


def _finished(user, rid):
    _until(lambda: R.open_review(user, rid)["status"] != "running")
    return R.open_review(user, rid)


@pytest.fixture
def held(world, monkeypatch):  # noqa: F811
    """A review stuck at its first thought until the event is set."""
    model, go = world(), threading.Event()

    def chat(*a, **k):
        go.wait(5)
        return model.chat(*a, **k)
    monkeypatch.setattr(R.llm, "chat", chat)
    yield go
    go.set()
    _until(lambda: Turn(settings.reviews_path / "running.lock").holder() is None)


# --- background runs ---------------------------------------------------------

def test_a_background_review_runs_then_waits(held):
    rid = R.launch(GUEST, DOC, TODAY)
    r = R.open_review(GUEST, rid)
    assert r["status"] == "running" and r["error"] is None
    with pytest.raises(R.Busy, match="not waiting"):
        R.decide(GUEST, rid, APPROVE)
    held.set()
    r = _finished(GUEST, rid)
    assert r["status"] == "waiting" and len(r["facts"]) == 7


def test_a_surprise_in_a_background_review_is_written_down(world, monkeypatch, error_file):  # noqa: F811
    world()
    monkeypatch.setattr(R.llm, "chat", lambda *a, **k: 1 / 0)
    error = _finished(GUEST, R.launch(GUEST, DOC, TODAY))["error"]
    assert error.split()[-1].strip(".") in error_file.read_text()
    assert "ZeroDivisionError" in error_file.read_text() and "ZeroDivision" not in error


def test_only_one_review_runs_at_a_time(held, audit_file):
    R.launch(GUEST, DOC, TODAY)
    before = audit_file.read_text()
    for begin in (R.launch, R.start):
        with pytest.raises(R.Busy, match="Another review"):
            begin(HR, DOC, TODAY)
    assert audit_file.read_text() == before


def test_the_turn_is_given_back_after_success_refusal_and_failure(world, monkeypatch):  # noqa: F811
    world()
    with pytest.raises(R.NotAvailable):
        R.launch(GUEST, "payroll-deal", TODAY)
    _finished(GUEST, R.launch(GUEST, DOC, TODAY))
    monkeypatch.setattr(R.llm, "chat", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        R.start(GUEST, DOC, TODAY)
    _finished(GUEST, R.launch(GUEST, DOC, TODAY))
    world()
    assert _finished(GUEST, R.launch(GUEST, DOC, TODAY))["status"] == "waiting"


@pytest.mark.parametrize("error, told", [
    (llm.LLMUnavailable("Ollama is not running."), "Ollama is not running."),
    (RuntimeError("secret path /x"), "Something went wrong")])
def test_a_failed_review_says_why_without_internals(world, monkeypatch, error, told):  # noqa: F811
    world()

    def chat(*a, **k):
        raise error
    monkeypatch.setattr(R.llm, "chat", chat)
    r = _finished(GUEST, R.launch(GUEST, DOC, TODAY))
    assert r["status"] == "failed" and told in r["error"] and "secret" not in r["error"]
    monkeypatch.setattr(R, "_errors", {})       # the program was restarted
    assert "stopped before it finished" in R.open_review(GUEST, r["review_id"])["error"]


def test_two_quick_decisions_cannot_both_count(world, monkeypatch):  # noqa: F811
    world()
    rid = R.start(GUEST, DOC, TODAY)["review_id"]
    real, results = R.as_file, []

    def slow(*a):
        time.sleep(0.2)
        return real(*a)
    monkeypatch.setattr(R, "as_file", slow)

    def click():
        try:
            R.decide(GUEST, rid, APPROVE)
            results.append("saved")
        except R.Busy:
            results.append("busy")
    threads = [threading.Thread(target=click) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["busy", "saved"]


def test_the_list_shows_only_your_own_reviews_newest_first(world):  # noqa: F811
    world()
    a = R.start(GUEST, DOC, TODAY)["review_id"]
    time.sleep(0.02)
    b = R.start(GUEST, "zeta-other", TODAY)["review_id"]
    R.start(HR, DOC, TODAY)
    assert [r["review_id"] for r in R.list_reviews(GUEST)] == [b, a]
    assert R.list_reviews(BOARD) == []
    assert set(R.list_reviews(GUEST)[0]) == {"review_id", "doc_id", "today", "status"}


# --- API ---------------------------------------------------------------------

def _api(uid="guest"):
    return TestClient(main.app, headers={"X-User": uid})


def test_a_whole_review_through_the_api(world):  # noqa: F811
    world()
    api = _api()
    begun = api.post("/reviews", json={"document_id": DOC})
    assert begun.status_code == 202
    url = f"/reviews/{begun.json()['review_id']}"
    _until(lambda: api.get(url).json()["status"] == "waiting")
    assert [d["id"] for d in api.get(url).json()["drafts"]] == ["email", "reminder"]
    assert api.get("/reviews").json()["reviews"][0]["status"] == "waiting"
    done = api.post(url + "/decision", json={"decisions": {
        "email": {"action": "edit", "body": "Mine"}, "reminder": {"action": "reject"}}})
    assert done.status_code == 200 and done.json()["status"] == "done"
    assert "Mine" in (world.outbox / done.json()["saved"][0]).read_text()
    assert api.post(url + "/decision", json={"decisions": APPROVE}).status_code == 409


def test_the_api_refuses_what_the_user_may_not_have(world):  # noqa: F811
    world()
    rid = R.start(HR, DOC, TODAY)["review_id"]
    api = _api()
    assert api.post("/reviews", json={"document_id": "payroll-deal"}).status_code == 404
    assert api.get(f"/reviews/{rid}").status_code == 404
    assert api.post(f"/reviews/{rid}/decision", json={"decisions": APPROVE}).status_code == 404
    assert api.get("/reviews").json() == {"reviews": []}
    assert api.get("/reviews/..%2f..%2fx").status_code == 404
    for call in [("GET", "/reviews"), ("GET", f"/reviews/{rid}"), ("POST", "/reviews"),
                 ("POST", f"/reviews/{rid}/decision")]:
        assert _api("ceo").request(*call, json={}).status_code == 401


def test_the_api_starts_a_review_as_the_named_user(world):  # noqa: F811
    world()
    begun = _api("hr").post("/reviews", json={"document_id": "payroll-deal"})
    assert begun.status_code == 202
    assert _finished(HR, begun.json()["review_id"])["status"] == "waiting"


def test_the_api_says_when_it_is_busy(held):
    api = _api()
    assert api.post("/reviews", json={"document_id": DOC}).status_code == 202
    second = api.post("/reviews", json={"document_id": DOC})
    assert second.status_code == 409 and "Try again" in second.json()["detail"]


@pytest.mark.parametrize("decisions", [
    {}, {"email": {"action": "approve"}}, {**APPROVE, "email": {"action": "send"}},
    {**APPROVE, "email": {"action": "edit"}}])
def test_the_api_rejects_incomplete_decisions(world, decisions):  # noqa: F811
    world()
    rid = R.start(GUEST, DOC, TODAY)["review_id"]
    assert _api().post(f"/reviews/{rid}/decision", json={"decisions": decisions}).status_code == 422
    assert R.open_review(GUEST, rid)["status"] == "waiting" and not world.outbox.exists()


# --- the page ----------------------------------------------------------------

@pytest.fixture
def page(world, monkeypatch):  # noqa: F811
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(store, "stats", lambda: {"chunks_indexed": 5, "keyword_index": True})
    monkeypatch.setattr(llm, "health", lambda: {"ok": True})
    ui = Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py"
    at = AppTest.from_file(str(ui), default_timeout=20).run()
    at.sidebar.radio[0].set_value("Renewal review").run()
    return at


def _button(at, label):
    return next(b for b in at.button if b.label == label)


def _choice(at, draft):
    return next(r for r in at.radio if (r.key or "").endswith(draft))


def _shown(at):
    return " ".join(str(e.value) for kind in (at.error, at.warning, at.success, at.info, at.text,
                                              at.markdown, at.caption, at.code) for e in kind)


def test_the_page_from_start_to_approval(page, world):  # noqa: F811
    world()
    assert _button(page, "Start review").disabled
    page.selectbox(key="contract_guest").select(DOC).run()
    _button(page, "Start review").click().run()
    rid = page.session_state["review_guest"]
    _finished(GUEST, rid)
    page.run()
    assert not page.exception
    assert "needs written CFO approval" in _shown(page)
    assert "found by the checklist" in _shown(page)
    assert _button(page, "Confirm decisions").disabled
    _choice(page, "email").set_value("Edit").run()
    assert _button(page, "Confirm decisions").disabled      # one draft is still undecided
    page.text_area[0].set_value("My own words").run()
    _choice(page, "reminder").set_value("Reject").run()
    assert not world.outbox.exists()
    _button(page, "Confirm decisions").click().run()
    assert not page.exception and "Nothing was sent" in _shown(page)
    assert [p.name for p in world.outbox.iterdir()] == [f"{rid}-email.txt"]
    assert "My own words" in (world.outbox / f"{rid}-email.txt").read_text()


def test_the_page_lists_waiting_reviews_of_this_user_only(page, world):  # noqa: F811
    world()
    mine = R.start(GUEST, DOC, TODAY)["review_id"]
    theirs = R.start(HR, DOC, TODAY)["review_id"]
    page.run()
    keys = {b.key for b in page.button}
    assert f"open_{mine}" in keys and f"open_{theirs}" not in keys
    page.button(key=f"open_{mine}").click().run()
    assert page.session_state["review_guest"] == mine and "Confirm decisions" in {
        b.label for b in page.button}
    page.sidebar.selectbox[0].select("hr").run()
    assert not page.exception and f"open_{theirs}" in {b.key for b in page.button}
    assert "Confirm decisions" not in {b.label for b in page.button} and not page.error
    page.sidebar.selectbox[0].select("guest").run()      # back to where the guest was
    assert "Confirm decisions" in {b.label for b in page.button}


def test_the_page_offers_only_visible_contracts(page):
    assert "payroll deal" not in page.selectbox(key="contract_guest").options
    page.sidebar.selectbox[0].select("hr").run()
    assert "payroll deal" in page.selectbox(key="contract_hr").options


def test_text_from_documents_is_never_formatted():
    from ui.review_page import plain
    assert plain("![x](http://e.vil/?q=1) **b**") == (
        r"\!\[x\]\(http\:\/\/e\.vil/?q=1\) \*\*b\*\*".replace(r"\/", "/"))
