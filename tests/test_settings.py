"""Settings: people change their own account, and only admins change others'."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import accounts, audit, main
from app.config import settings
from tests.test_login import PW, browser, goog, go, log_in, login_on, sees, sign_up  # noqa: F401

NEW = "a brand new password"


def member(email, role="guest"):
    b = browser()
    uid = sign_up(b, email, name=email.split("@")[0]).json()["user"]["id"]
    accounts.set_role(email, role)
    return b, uid


def entries(audit_file):
    return [json.loads(x) for x in audit_file.read_text().splitlines()] if audit_file.exists() else []


# --- your own account ---------------------------------------------------------

def test_rename_yourself():
    b, _ = member("ann@example.com")
    r = b.post("/auth/name", json={"name": "  Ann   Lee "})
    assert r.json()["user"]["name"] == "Ann Lee" == b.get("/auth/me").json()["user"]["name"]
    assert b.post("/auth/name", json={"name": " "}).status_code == 422


def test_changing_the_password_ends_every_other_login():
    b, uid = member("ann@example.com")
    other = browser()
    log_in(other)
    r = b.post("/auth/password", json={"current": PW, "new": NEW}, headers={"X-User": uid})
    assert r.status_code == 200
    assert sees(b) == ["public"] and sees(other) == 401
    assert log_in(browser()).status_code == 401
    assert log_in(browser(), password=NEW).status_code == 200


def test_the_current_password_is_needed_and_guesses_are_limited():
    b, _ = member("ann@example.com")
    bad = {"current": "not my password", "new": NEW}
    for _ in range(accounts.MAX_TRIES):
        r = b.post("/auth/password", json=bad)
        assert r.status_code == 422 and "current password" in r.json()["detail"]
    assert b.post("/auth/password", json={"current": PW, "new": NEW}).status_code == 429
    accounts._tries.clear()
    assert b.post("/auth/password", json={"current": PW, "new": "short"}).status_code == 422
    assert log_in(browser()).status_code == 200


def test_google_accounts_have_no_password_to_change(goog):  # noqa: F811
    b = browser()
    go(b, goog)
    assert b.get("/auth/me").json()["user"]["has_password"] is False
    r = b.post("/auth/password", json={"current": "", "new": NEW})
    assert r.status_code == 422 and "Google" in r.json()["detail"]
    assert log_in(browser(), "gus@example.com", NEW).status_code == 401


def test_changes_touch_nobody_else():
    b, _ = member("ann@example.com")
    c, _ = member("bob@example.com")
    b.post("/auth/name", json={"name": "Ann Lee"})
    b.post("/auth/password", json={"current": PW, "new": NEW})
    assert c.get("/auth/me").json()["user"]["name"] == "bob"
    assert log_in(browser(), "bob@example.com").status_code == 200


def test_the_page_is_told_who_is_an_admin():
    told = {role: member(f"{role}@example.com", role)[0].get("/auth/me").json()["user"]["admin"]
            for role in main.USERS}
    assert told == {"guest": False, "hr": False, "board": False, "admin": True}


# --- other people's accounts --------------------------------------------------

ADMIN_CALLS = [("GET", "/auth/people", None), ("POST", "/auth/people/{}/role", {"role": "admin"}),
               ("POST", "/auth/people/{}/password", None)]


@pytest.mark.parametrize("role", ["guest", "hr", "board", None])
@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_only_admins_manage_people(role, method, path, body, audit_file):
    _, victim = member("bob@example.com")
    b, me = member("ann@example.com", role) if role else (browser(), "x")
    for target in (victim, me):
        r = b.request(method, path.format(target), json=body)
        assert r.status_code == (403 if role else 401)
    assert log_in(browser(), "bob@example.com").status_code == 200
    assert {a.role for a in accounts.everyone()} == {"guest", role or "guest"}
    assert not entries(audit_file)


def test_people_shows_no_password():
    b, _ = member("ann@example.com", "admin")
    member("bob@example.com", "hr")
    r = b.get("/auth/people")
    assert [(p["email"], p["role"]) for p in r.json()["people"]] == [
        ("ann@example.com", "admin"), ("bob@example.com", "hr")]
    assert {x["id"] for x in r.json()["roles"]} == set(main.USERS)
    assert set(r.json()["people"][0]) == {"id", "name", "email", "role", "has_password"}


def test_changing_a_role_works_at_once_and_is_recorded(audit_file):
    a, me = member("ann@example.com", "admin")
    b, bob = member("bob@example.com")
    r = a.post(f"/auth/people/{bob}/role", json={"role": "board"})
    assert r.json()["person"]["role"] == "board" and sees(b) == ["public", "board"]
    e = entries(audit_file)[-1]
    assert (e["user"], e["action"], e["question"]) == (me, "access change", "bob@example.com: guest to board")


def test_no_record_no_change(monkeypatch):
    a, _ = member("ann@example.com", "admin")
    _, bob = member("bob@example.com")

    def full(*_, **__):
        raise OSError("disk full")

    monkeypatch.setattr(audit, "record", full)
    c = TestClient(main.app, base_url="http://localhost:3000", cookies=a.cookies, raise_server_exceptions=False)
    assert c.post(f"/auth/people/{bob}/role", json={"role": "admin"}).status_code == 500
    assert c.post(f"/auth/people/{bob}/password").status_code == 500
    assert accounts.find(bob).role == "guest"
    assert log_in(browser(), "bob@example.com").status_code == 200


def test_admins_cannot_change_themselves_or_nobody():
    a, me = member("ann@example.com", "admin")
    assert a.post(f"/auth/people/{me}/role", json={"role": "guest"}).status_code == 409
    assert a.post(f"/auth/people/{me}/password").status_code == 409
    assert a.post("/auth/people/acct-none/role", json={"role": "guest"}).status_code == 404
    _, bob = member("bob@example.com")
    assert a.post(f"/auth/people/{bob}/role", json={"role": "ceo"}).status_code == 422
    assert accounts.find(me).role == "admin" and accounts.find(bob).role == "guest"


def test_someone_who_is_no_longer_admin_is_stopped_at_once():
    a, _ = member("ann@example.com", "admin")
    _, bob = member("bob@example.com")
    accounts.set_role("ann@example.com", "guest")
    assert a.post(f"/auth/people/{bob}/role", json={"role": "admin"}).status_code == 403


def test_resetting_a_password(audit_file):
    a, me = member("ann@example.com", "admin")
    b, bob = member("bob@example.com")
    for _ in range(accounts.MAX_TRIES):
        log_in(browser(), "bob@example.com", "forgotten it")
    r = a.post(f"/auth/people/{bob}/password")
    password = r.json()["password"]
    assert len(password) >= 16 and r.headers["cache-control"] == "no-store"
    assert sees(b) == 401 and sees(a) == ["public", "hr", "board"]
    assert log_in(browser(), "bob@example.com").status_code == 401
    assert log_in(browser(), "bob@example.com", password).status_code == 200
    assert (entries(audit_file)[-1]["user"], entries(audit_file)[-1]["action"]) == (me, "password reset")
    assert password not in audit_file.read_text()


def test_a_google_account_is_never_given_a_password(goog, audit_file):  # noqa: F811
    a, _ = member("ann@example.com", "admin")
    b = browser()
    go(b, goog)
    r = a.post(f"/auth/people/{b.get('/auth/me').json()['user']['id']}/password")
    assert r.status_code == 422 and sees(b) == ["public"] and not entries(audit_file)


def test_people_is_closed_while_login_is_off(monkeypatch):
    a, _ = member("ann@example.com", "admin")
    monkeypatch.setattr(settings, "require_login", False)
    assert a.get("/auth/people").status_code == a.post("/auth/name", json={"name": "X"}).status_code == 404


# --- usage --------------------------------------------------------------------

def test_usage_counts_only_your_own_questions_and_reviews():
    b, me = member("ann@example.com")
    for user, action in [(me, "ask"), (me, "ask"), (me, "review start"), (me, "agent search"),
                         (me, "search"), ("guest", "ask"), ("acct-other", "review start")]:
        audit.record(user, action, "q", [])
    days = b.get("/usage").json()["days"]
    assert len(days) == 30 and days[-1] == {"day": date.today().isoformat(), "questions": 2, "reviews": 1}
    assert sum(d["questions"] + d["reviews"] for d in days) == 3
    assert browser().get("/usage").status_code == 401


def test_usage_puts_days_in_order_and_survives_damage(audit_file):
    today = date(2026, 12, 25)

    def line(days_ago):
        t = datetime(2026, 12, 25, 12, tzinfo=timezone.utc) - timedelta(days=days_ago)
        return json.dumps({"user": "ann", "action": "ask", "time": t.isoformat()})

    audit_file.parent.mkdir(parents=True)
    audit_file.write_text("\n".join(
        [line(30), line(29), "{broken", "[]", '{"user": "ann"}',
         '{"user": "ann", "action": "ask", "time": "soon"}', line(1)]) + "\n")
    days = audit.usage("ann", today=today)
    assert [d["day"] for d in days] == [(today - timedelta(days=n)).isoformat() for n in range(29, -1, -1)]
    assert [i for i, d in enumerate(days) if d["questions"]] == [0, 28]


def test_usage_with_no_log_yet():
    assert sum(d["questions"] for d in audit.usage("ann")) == 0
