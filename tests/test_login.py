"""Login: the server decides who is asking, whatever the browser claims."""

import base64
import json
import os
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import accounts, google, main
from app.config import settings

SITE = "http://localhost:3000"
PW = "correct horse battery"


@pytest.fixture(autouse=True)
def login_on(monkeypatch, accounts_file):
    monkeypatch.setattr(settings, "require_login", True)
    monkeypatch.setattr(settings, "site_url", SITE)
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", SecretStr(""))
    accounts._tries.clear()
    # what a request may see is what reaches the store
    monkeypatch.setattr(main.store, "visible_documents",
                        lambda *, allowed_tags: {t: t for t in allowed_tags})


def browser():
    return TestClient(main.app, base_url="http://localhost:3000")


def sign_up(b, email="ann@example.com", password=PW, name="Ann"):
    return b.post("/auth/signup", json={"name": name, "email": email, "password": password})


def log_in(b, email="ann@example.com", password=PW):
    return b.post("/auth/login", json={"email": email, "password": password})


def sees(b, **kw):
    r = b.get("/documents", **kw)
    return [d["id"] for d in r.json()["documents"]] if r.status_code == 200 else r.status_code


# --- who may ask --------------------------------------------------------------

@pytest.mark.parametrize("method,path,body", [
    ("GET", "/documents", None), ("POST", "/ask", {"question": "what?"}),
    ("POST", "/search", {"query": "what?"}), ("GET", "/reviews", None),
    ("POST", "/reviews", {"document_id": "x"}), ("GET", "/reviews/abc", None),
    ("POST", "/reviews/abc/decision", {"decisions": {}})])
def test_nothing_works_without_a_login(method, path, body):
    for headers in ({}, {"X-User": "admin"}, {"Cookie": "chunktra_session=guess"}):
        assert browser().request(method, path, json=body, headers=headers).status_code == 401


def test_new_accounts_are_guests_and_cannot_claim_more():
    b = browser()
    r = b.post("/auth/signup", json={"name": "Ann", "email": "ann@example.com", "password": PW,
                                     "role": "admin", "sees": ["board"]})
    assert r.status_code == 201 and r.json()["user"]["sees"] == ["public"]
    assert sees(b) == ["public"]
    assert sees(b, headers={"X-User": "admin"}) == 401
    assert sees(b, headers={"X-User": r.json()["user"]["id"]}) == ["public"]


def test_the_demo_users_are_not_offered():
    assert browser().get("/users").json() == {"users": []}


def test_a_new_role_works_on_the_next_request_both_ways():
    b = browser()
    sign_up(b)
    accounts.set_role(" Ann@Example.com ", "board")
    assert sees(b) == ["public", "board"]
    accounts.set_role("ann@example.com", "guest")
    assert sees(b) == ["public"]


def test_a_role_that_no_longer_exists_means_guest():
    b = browser()
    sign_up(b)
    with accounts._db() as db:
        db.execute("UPDATE accounts SET role = 'ceo'")
    assert sees(b) == ["public"]


def test_set_role_refuses_unknown_roles_and_people():
    sign_up(browser())
    with pytest.raises(accounts.AccountError, match="Unknown access"):
        accounts.set_role("ann@example.com", "ceo")
    with pytest.raises(accounts.AccountError, match="No account"):
        accounts.set_role("bob@example.com", "hr")


def test_two_guests_are_different_people():
    a, b = browser(), browser()
    one, two = sign_up(a).json()["user"]["id"], sign_up(b, "bob@example.com").json()["user"]["id"]
    assert one != two and not {one, two} & set(main.USERS)


# --- signing up, in and out ---------------------------------------------------

def test_log_out_ends_the_session_on_the_server():
    b = browser()
    sign_up(b)
    ticket = b.cookies["chunktra_session"]
    assert b.post("/auth/logout").status_code == 200
    assert "chunktra_session" not in b.cookies
    assert sees(browser(), headers={"Cookie": f"chunktra_session={ticket}"}) == 401


def test_log_in_again_gives_a_new_ticket_and_ends_the_old_one():
    b = browser()
    sign_up(b)
    old = b.cookies["chunktra_session"]
    assert log_in(b, " ANN@example.com ").status_code == 200
    assert b.cookies["chunktra_session"] != old and sees(b) == ["public"]
    assert sees(browser(), headers={"Cookie": f"chunktra_session={old}"}) == 401


def test_a_session_runs_out(monkeypatch):
    b = browser()
    sign_up(b)
    # sent by hand: the test browser would throw an old cookie away by itself
    ticket = {"Cookie": f"chunktra_session={b.cookies['chunktra_session']}"}
    now = time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + 14 * 86400 - 60)
    assert sees(browser(), headers=ticket) == ["public"]
    monkeypatch.setattr(accounts.time, "time", lambda: now + 14 * 86400 + 5)
    assert sees(browser(), headers=ticket) == 401


def test_wrong_email_and_wrong_password_look_the_same():
    sign_up(browser())
    wrong, unknown = log_in(browser(), password="not the password"), log_in(browser(), "bob@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers


def test_guessing_is_stopped_even_for_the_right_password():
    sign_up(browser())
    for _ in range(accounts.MAX_TRIES):
        assert log_in(browser(), password="wrong wrong wrong").status_code == 401
    assert log_in(browser()).status_code == 429
    assert sign_up(browser(), "bob@example.com").status_code == 201
    assert log_in(browser(), "bob@example.com").status_code == 200


def test_a_right_password_clears_the_count():
    sign_up(browser())
    for _ in range(2):
        for _ in range(accounts.MAX_TRIES - 1):
            log_in(browser(), password="wrong wrong wrong")
        assert log_in(browser()).status_code == 200


def test_one_account_per_email():
    sign_up(browser())
    again = sign_up(browser(), "ANN@example.com", "another password")
    assert again.status_code == 409 and "set-cookie" not in again.headers
    assert log_in(browser()).status_code == 200


@pytest.mark.parametrize("kw", [
    {"email": "ann"}, {"email": "a b@example.com"}, {"email": "a@" + "x" * 260 + ".com"},
    {"password": "short"}, {"password": "x" * 201}, {"name": "  "}, {"name": "x" * 81}])
def test_bad_details_are_explained(kw):
    r = sign_up(browser(), **kw)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_the_file_holds_no_password_or_ticket_and_is_private(accounts_file):
    b = browser()
    sign_up(b)
    sign_up(browser(), "bob@example.com")
    raw = accounts_file.read_bytes()
    assert PW.encode() not in raw and b.cookies["chunktra_session"].encode() not in raw
    with accounts._db() as db:       # the same password, two different hashes
        assert len({r["password"] for r in db.execute("SELECT password FROM accounts")}) == 2
    assert os.stat(accounts_file).st_mode & 0o077 == 0
    assert os.stat(accounts_file.parent).st_mode & 0o077 == 0


def test_the_cookie_is_out_of_reach_of_scripts_and_other_sites(monkeypatch):
    cookie = sign_up(browser()).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    monkeypatch.setattr(settings, "site_url", "https://chunktra.example/")
    assert "secure" in sign_up(browser(), "bob@example.com").headers["set-cookie"].lower()


def test_other_sites_cannot_make_changes():
    b = browser()
    sign_up(b)
    for origin in ("https://evil.example", "http://localhost:9999", "null"):
        assert b.post("/auth/logout", headers={"Origin": origin}).status_code == 403
        assert b.post("/reviews", json={"document_id": "x"}, headers={"Origin": origin}).status_code == 403
    assert sees(b) == ["public"]
    assert b.post("/auth/logout", headers={"Origin": SITE}).status_code == 200


def test_with_login_off_there_is_nothing_to_log_in_to(monkeypatch):
    monkeypatch.setattr(settings, "require_login", False)
    b = browser()
    assert b.get("/auth/me").json() == {"login": False, "google": False, "invite": False, "online_ai": False, "user": None}
    assert sign_up(b).status_code == log_in(b).status_code == b.get("/auth/google").status_code == 404
    assert sees(b, headers={"X-User": "board"}) == ["public", "board"]


def test_me_says_who_is_logged_in():
    b = browser()
    assert b.get("/auth/me").json() == {"login": True, "google": False, "invite": False, "online_ai": False, "user": None}
    user = sign_up(b).json()["user"]
    assert b.get("/auth/me").json()["user"] == user
    assert (user["name"], user["email"]) == ("Ann", "ann@example.com")


def test_the_terminal_command(capsys):
    sign_up(browser())
    assert accounts.main(["access", "ann@example.com", "admin"]) == 0
    assert accounts.main(["access", "bob@example.com", "admin"]) == 1
    assert accounts.main([]) == 2
    capsys.readouterr()
    assert accounts.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "ann@example.com" in out and "admin" in out and "$" not in out


def test_the_older_page_does_not_go_round_the_login():
    from streamlit.testing.v1 import AppTest

    page = AppTest.from_file("../ui/streamlit_app.py").run(timeout=30)
    assert not page.exception and not page.selectbox and SITE in page.info[0].value


# --- Google -------------------------------------------------------------------

@pytest.fixture
def goog(monkeypatch):
    """Google set up, answering with whatever `claims` says."""
    monkeypatch.setattr(settings, "google_client_id", "our-id")
    monkeypatch.setattr(settings, "google_client_secret", SecretStr("our-secret"))
    state = {"claims": {}, "sent": [], "status": 200, "tokens": None}

    def post(url, data, timeout):
        state["sent"].append(data)
        body = base64.urlsafe_b64encode(json.dumps(state["claims"]).encode()).rstrip(b"=").decode()
        return httpx.Response(state["status"], json=state["tokens"] or {"id_token": f"h.{body}.s"},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(google.httpx, "post", post)
    return state


def go(b, goog, *, state=None, **claims):
    """Start, then come back from Google. Returns where the browser ends up."""
    asked = parse_qs(urlparse(b.get("/auth/google", follow_redirects=False).headers["location"]).query)
    goog["asked"] = {k: v[0] for k, v in asked.items()}
    goog["claims"] = {"iss": "https://accounts.google.com", "aud": "our-id", "sub": "g-1",
                      "exp": time.time() + 60, "nonce": asked["nonce"][0], "name": "Gus",
                      "email": "gus@example.com", "email_verified": True, **claims}
    r = b.get("/auth/google/callback", follow_redirects=False,
              params={"code": "one-time", "state": state or asked["state"][0]})
    assert r.status_code == 302
    return r.headers["location"]


def test_google_makes_a_guest_once_and_finds_it_again(goog):
    b = browser()
    assert go(b, goog) == f"{SITE}/"
    me = b.get("/auth/me").json()
    assert me["google"] is True and me["user"]["email"] == "gus@example.com" and sees(b) == ["public"]
    c = browser()
    go(c, goog, email="new@example.com")       # their id counts, not the address
    assert c.get("/auth/me").json()["user"] == me["user"]


def test_google_is_asked_properly(goog):
    go(browser(), goog)
    asked, sent = goog["asked"], goog["sent"][0]
    assert asked["redirect_uri"] == sent["redirect_uri"] == f"{SITE}/api/auth/google/callback"
    digest = google.hashlib.sha256(sent["code_verifier"].encode()).digest()
    assert asked["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert "our-secret" not in str(asked) and sent["client_secret"] == "our-secret"


@pytest.mark.parametrize("wrong", [
    {"iss": "https://evil.example"}, {"aud": "someone-else"}, {"exp": 1}, {"nonce": "other"},
    {"email_verified": False}, {"email_verified": "true"}, {"state": "forged"}, {"email": None}])
def test_a_doubtful_reply_logs_nobody_in(goog, wrong):
    b = browser()
    assert go(b, goog, **wrong) == f"{SITE}/login?problem=google"
    assert sees(b) == 401


def test_a_reply_this_browser_did_not_ask_for_is_refused(goog):
    b = browser()
    r = b.get("/auth/google/callback", params={"code": "x", "state": "y"}, follow_redirects=False)
    assert r.headers["location"].endswith("problem=google") and not goog["sent"]


@pytest.mark.parametrize("bad", [{"status": 400}, {"tokens": {"error": "x"}}, {"tokens": {"id_token": "x"}}])
def test_google_failing_is_not_a_crash(goog, bad):
    goog.update(bad)
    assert go(browser(), goog) == f"{SITE}/login?problem=google"


def test_google_does_not_take_over_a_password_account(goog):
    sign_up(browser(), "gus@example.com")
    b = browser()
    assert go(b, goog) == f"{SITE}/login?problem=password"
    assert sees(b) == 401


def test_a_google_account_has_no_password_to_guess(goog):
    go(browser(), goog)
    for guess in ("", "None", "0" * 64):
        assert log_in(browser(), "gus@example.com", guess).status_code == 401


def test_cancelling_at_google(goog):
    r = browser().get("/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert r.headers["location"] == f"{SITE}/login?problem=cancelled"


def test_google_is_hidden_until_it_is_set_up():
    b = browser()
    assert b.get("/auth/google").status_code == b.get("/auth/google/callback").status_code == 404
