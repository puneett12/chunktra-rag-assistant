"""The version strangers can reach: invites, limits, and one server for everything."""

import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import accounts, google, limits, main, public
from app.agent import review
from app.config import settings

URL = "https://demo.example.test"
PW = "correct horse battery"


@pytest.fixture(autouse=True)
def public_settings(monkeypatch, accounts_file):
    for name, value in {"require_login": True, "invite_only": True, "questions_per_day": 3,
                        "reviews_per_day": 1, "site_questions_per_day": 100,
                        "site_reviews_per_day": 100, "sign_ups_per_day": 100, "site_url": URL, "google_client_id": "",
                        "google_client_secret": SecretStr("")}.items():
        monkeypatch.setattr(settings, name, value)
    accounts._tries.clear()
    limits._used.clear()
    monkeypatch.setattr(main, "answer_question", lambda q, **k: {
        "question": q, "answer": "Yes [1]", "sources": [], "grounded": True})


@pytest.fixture
def site(tmp_path):
    out = tmp_path / "out"
    (out / "_next/static").mkdir(parents=True)
    (out / "login").mkdir()             # the build makes a folder beside login.html
    for name in ("index", "login", "404"):
        (out / f"{name}.html").write_text(f"page {name}")
    (out / "_next/static/a.js").write_text("script")
    (tmp_path / "secret.txt").write_text("secret")
    return out


@pytest.fixture
def browser(site):
    return lambda: TestClient(public.build(site), base_url=URL)


def sign_up(b, invite=None, email="ann@example.com", **more):
    return b.post("/api/auth/signup", json={"name": "Ann", "email": email, "password": PW,
                                            "invite": accounts.new_invite() if invite is None else invite, **more})


def ask(b, **kw):
    return b.post("/api/ask", json={"question": "Is it?", **kw})


# --- invites ------------------------------------------------------------------

@pytest.mark.parametrize("code", ["", "0000-0000-0000-0000", "guess", " "])
def test_no_sign_up_without_an_invite(browser, code):
    assert sign_up(browser(), code).status_code == 403
    assert accounts.everyone() == []


def test_leaving_the_code_out_is_refused_too(browser):
    r = browser().post("/api/auth/signup", json={"name": "A", "email": "a@example.com", "password": PW})
    assert r.status_code == 403 and accounts.everyone() == []


def test_a_code_works_once_and_makes_a_guest(browser):
    code = accounts.new_invite()
    r = sign_up(browser(), code)
    assert r.status_code == 201 and r.json()["user"]["sees"] == ["public"]
    assert sign_up(browser(), code, "bob@example.com").status_code == 403


def test_a_code_may_be_typed_loosely(browser):
    code = accounts.new_invite()
    assert sign_up(browser(), f" {code.replace('-', ' ').upper()} ").status_code == 201


def test_a_code_runs_out(browser, monkeypatch):
    code, now = accounts.new_invite(), time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + accounts.INVITE_DAYS * 86400 + 1)
    assert sign_up(browser(), code).status_code == 403
    with pytest.raises(accounts.InviteNeeded):      # the last word says so too
        accounts._insert("a@example.com", "A", "x$y", None, code)


def test_a_failed_sign_up_does_not_use_up_the_code(browser):
    sign_up(browser())
    code = accounts.new_invite()
    assert sign_up(browser(), code).status_code == 409          # the email is taken
    assert sign_up(browser(), code, "bob@example.com").status_code == 201


def test_one_code_two_people_at_once():
    """Both pass the first check; only one may get an account."""
    code = accounts.new_invite()

    def go(i):
        try:
            return accounts._insert(f"p{i}@example.com", "P", "x$y", None, code)
        except accounts.InviteNeeded:
            return None
    with ThreadPoolExecutor(8) as pool:
        assert sum(a is not None for a in pool.map(go, range(8))) == 1
    assert len(accounts.everyone()) == 1


def test_a_wrong_code_costs_no_hashing(browser, monkeypatch):
    monkeypatch.setattr(accounts, "_scrypt", lambda *a: pytest.fail("hashed"))
    assert sign_up(browser(), "guess").status_code == 403


def test_codes_are_not_kept_readable(accounts_file):
    code = accounts.new_invite()
    data = accounts_file.read_bytes()
    assert code.encode() not in data and code.replace("-", "").encode() not in data


def test_google_does_not_get_round_the_invite(monkeypatch):
    with pytest.raises(accounts.InviteNeeded):
        accounts.google_log_in("g-1", "gus@example.com", "Gus")
    monkeypatch.setattr(settings, "invite_only", False)
    known = accounts.google_log_in("g-1", "gus@example.com", "Gus")
    monkeypatch.setattr(settings, "invite_only", True)
    assert accounts.google_log_in("g-1", "gus@example.com", "Gus") == known


def test_google_says_an_invite_is_needed(browser, monkeypatch):
    monkeypatch.setattr(google, "enabled", lambda: True)
    monkeypatch.setattr(google, "finish", lambda *a: {"google_id": "g", "email": "g@example.com", "name": "G"})
    r = browser().get("/api/auth/google/callback?code=c&state=s", follow_redirects=False)
    assert r.headers["location"] == f"{URL}/login?problem=invite"
    assert "chunktra_session" not in str(r.headers)


def test_the_page_is_told_to_ask_for_a_code(browser):
    assert browser().get("/api/auth/me").json()["invite"] is True


def test_the_invite_command(capsys, browser):
    assert accounts.main(["invite"]) == 0
    assert sign_up(browser(), capsys.readouterr().out.splitlines()[0]).status_code == 201


# --- limits -------------------------------------------------------------------

def test_questions_run_out_for_one_person_only(browser):
    ann, bob = browser(), browser()
    sign_up(ann), sign_up(bob, email="bob@example.com")
    assert [ask(ann).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert "3 questions" in ask(ann).json()["detail"]
    assert ask(bob).status_code == 200


def test_searches_and_questions_share_the_limit(browser, monkeypatch):
    monkeypatch.setattr(main, "search", lambda q, **k: [])
    b = browser()
    sign_up(b)
    assert [b.post("/api/search", json={"query": "is it"}).status_code for _ in range(4)] == [200] * 3 + [429]
    assert ask(b).status_code == 429


def test_reviews_have_their_own_limit_and_a_busy_one_is_free(browser, monkeypatch):
    b = browser()
    sign_up(b)
    start = lambda: b.post("/api/reviews", json={"document_id": "x"}).status_code   # noqa: E731

    def busy(*a):
        raise review.Busy("busy")
    monkeypatch.setattr(review, "launch", busy)
    assert [start(), start()] == [409, 409]
    monkeypatch.setattr(review, "launch", lambda *a: "r1")
    assert [ask(b).status_code for _ in range(3)] == [200] * 3
    assert [start(), start()] == [202, 429]


def test_the_limit_ends_after_a_day(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: now[0])
    with limits.counted("a", "question", 1):
        pass
    now[0] += limits.DAY - 1
    with pytest.raises(limits.LimitReached):
        with limits.counted("a", "question", 1):
            pass
    now[0] += 1
    with limits.counted("a", "question", 1):
        pass


def test_each_use_comes_back_a_day_after_it(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: now[0])
    for later in (0, limits.DAY - 10, 10):
        now[0] += later
        with limits.counted("a", "question", 2):
            pass
    with pytest.raises(limits.LimitReached):
        with limits.counted("a", "question", 2):
            pass


def test_no_limit_by_default():
    for _ in range(5):
        with limits.counted("a", "question", 0):
            pass
    assert not limits._used


@pytest.mark.parametrize("body", [{"question": "x" * 2001}, {"top_k": 101}, {"top_k": 0}])
def test_oversized_questions_are_refused(browser, body):
    b = browser()
    sign_up(b)
    assert ask(b, **body).status_code == 422


# --- the server ---------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"require_login": False}, {"questions_per_day": 0}, {"reviews_per_day": 0},
    {"site_questions_per_day": 0}, {"site_reviews_per_day": 0}, {"sign_ups_per_day": 0}])
def test_it_refuses_to_start_without_its_protections(site, monkeypatch, change):
    for name, value in change.items():
        monkeypatch.setattr(settings, name, value)
    with pytest.raises(public.NotSafe):
        public.build(site)


def test_it_refuses_to_start_without_the_website(tmp_path):
    with pytest.raises(public.NotSafe):
        public.build(tmp_path)


def test_pages(browser):
    b = browser()
    assert b.get("/").text == "page index"
    for address in ("/login", "/login?problem=google"):
        r = b.get(address, follow_redirects=False)
        assert (r.status_code, r.text) == (200, "page login")
        assert r.headers["cache-control"] == "no-cache"
    r = b.get("/nothing-here")
    assert (r.status_code, r.text) == (404, "page 404")
    assert "immutable" in b.get("/_next/static/a.js").headers["cache-control"]


@pytest.mark.parametrize("address", ["/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/../secret"])
def test_only_the_website_folder_is_served(browser, address):
    r = browser().get(address)
    assert r.status_code == 404 and "secret" not in r.text


@pytest.mark.parametrize("address", ["/api/docs", "/api/docs/", "/api/openapi.json", "/api/redoc"])
def test_the_api_manual_is_not_public(browser, address):
    assert browser().get(address).status_code == 404


def test_health_says_only_ready_or_not(browser, monkeypatch):
    for ready, status in ((True, 200), (False, 503)):
        monkeypatch.setattr(public.health, "check", lambda: {"ready": ready, "index": "/Users/me/x"})
        for address in ("/api/health", "/api/health/"):
            r = browser().get(address, follow_redirects=False)
            assert (r.status_code, r.json()) == (status, {"ready": ready})


def test_strangers_get_nothing(browser):
    b = browser()
    for address in ("/api/documents", "/api/reviews", "/api/usage", "/api/auth/people"):
        assert b.get(address, headers={"X-User": "admin"}).status_code == 401
    assert ask(b).status_code == 401
    assert b.get("/api/users").json() == {"users": []}


def test_a_huge_body_is_refused_before_it_is_read(browser):
    b = browser()
    read = []

    def body():
        read.append(1)
        yield b"{}"
    r = b.post("/api/auth/login", content=b"x", headers={"Content-Length": str(public.MAX_BODY + 1)})
    assert r.status_code == 413
    assert b.post("/api/auth/login", content=body()).status_code == 411
    assert b.post("/api/auth/login", content=b"x", headers={"Content-Length": "-1"}).status_code == 413


def test_uploads_may_be_larger_but_need_an_admin(browser):
    big = b"x" * (public.MAX_BODY + 1)
    headers = {"X-File-Name": "a.txt", "X-File-Access": "public"}
    b = browser()
    assert b.post("/api/documents", content=big, headers=headers).status_code == 401
    sign_up(b)
    assert b.post("/api/documents", content=big, headers=headers).status_code == 403


def test_safety_headers_everywhere(browser):
    b = browser()
    for address in ("/", "/nothing", "/api/auth/me", "/api/docs"):
        h = b.get(address).headers
        assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"


def test_the_login_cookie_only_travels_encrypted(browser):
    cookie = sign_up(browser()).headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie


def test_other_sites_cannot_use_the_login(browser):
    b = browser()
    sign_up(b)
    r = b.post("/api/ask", json={"question": "Is it?"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert b.post("/api/ask", json={"question": "Is it?"}, headers={"Origin": URL}).status_code == 200


# --- its own data -------------------------------------------------------------

@pytest.fixture
def script():
    path = Path(__file__).parent.parent / "scripts/public.py"
    spec = importlib.util.spec_from_file_location("public_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_public_documents_are_copied(script, tmp_path):
    raw, samples = tmp_path / "raw", tmp_path / "samples"
    (raw / "uploads/public").mkdir(parents=True)
    samples.mkdir()
    for name in ("Acme_2020_10-K_EX-10.1_Agreement.pdf", "B_1-A_EX1A-6 MAT CTRCT.pdf", "salaries.pdf",
                 "AgentMesh.docx", "private.txt", "uploads/public/C_EX-10.1.pdf"):
        (raw / name).write_text("x")
    (samples / "abc.txt").write_text("x")
    assert [p.name for p in script.documents(raw, samples)] == [
        "abc.txt", "Acme_2020_10-K_EX-10.1_Agreement.pdf", "B_1-A_EX1A-6 MAT CTRCT.pdf"]


def test_every_place_it_writes_is_its_own(script):
    from app.config import Settings

    places = [f for f, d in ((n, f.default) for n, f in Settings.model_fields.items())
              if isinstance(d, str) and d.startswith("data/") and not d.endswith((".yaml",))]
    assert len(places) >= 7
    for name in places:
        assert script.FIXED[name.upper()].startswith("data/public/"), name


def test_limits_in_the_env_file_win_over_the_usual_ones(script):
    from app.config import Settings

    ours = Settings(_env_file=None, questions_per_day=7, reviews_per_day=0)
    script.set_limits(ours)
    assert (ours.questions_per_day, ours.reviews_per_day) == (7, 5)
    assert all(getattr(ours, name) > 0 for name in public.LIMITS)


# --- open to anyone -----------------------------------------------------------

@pytest.fixture
def open_site(monkeypatch, browser):
    monkeypatch.setattr(settings, "invite_only", False)
    return browser


def test_without_invites_anyone_signs_up_as_a_guest(open_site):
    b = open_site()
    assert b.get("/api/auth/me").json()["invite"] is False
    r = sign_up(b, "")
    assert r.status_code == 201 and r.json()["user"]["sees"] == ["public"]


def test_more_accounts_do_not_give_more_questions(open_site, monkeypatch):
    monkeypatch.setattr(settings, "site_questions_per_day", 2)
    monkeypatch.setattr(settings, "site_reviews_per_day", 1)
    monkeypatch.setattr(review, "launch", lambda *a: "r1")
    people = [open_site() for _ in range(3)]
    for i, b in enumerate(people):
        sign_up(b, "", f"p{i}@example.com")
    assert [ask(b).status_code for b in people] == [200, 200, 429]
    assert "This site" in ask(people[2]).json()["detail"]
    assert [b.post("/api/reviews", json={"document_id": "x"}).status_code for b in people] == [202, 429, 429]


def test_a_person_who_has_run_out_uses_nothing_of_the_site(open_site, monkeypatch):
    monkeypatch.setattr(settings, "site_questions_per_day", 4)
    greedy, other = open_site(), open_site()
    sign_up(greedy, ""), sign_up(other, "", "o@example.com")
    assert [ask(greedy).status_code for _ in range(8)] == [200] * 3 + [429] * 5
    assert ask(other).status_code == 200


def test_strangers_cannot_lock_an_admin_out_nor_admins_strangers(open_site, monkeypatch):
    monkeypatch.setattr(settings, "site_questions_per_day", 1)
    boss, other = open_site(), open_site()
    sign_up(boss, "", "boss@example.com"), sign_up(other, "")
    accounts.set_role("boss@example.com", "admin")
    assert ask(boss).status_code == 200                                    # not counted in the site's
    assert [ask(other).status_code for _ in range(2)] == [200, 429]
    assert [ask(boss).status_code for _ in range(3)] == [200, 200, 429]    # but in their own


def test_a_failed_question_is_given_back_to_the_site(monkeypatch):
    for _ in range(3):
        with pytest.raises(ValueError):
            with limits.counted("a", "question", 5, 1):
                raise ValueError
    assert not limits._used


def test_new_accounts_run_out_but_failed_ones_do_not_count(open_site, monkeypatch):
    monkeypatch.setattr(settings, "sign_ups_per_day", 2)
    tries = [sign_up(open_site(), "", e).status_code for e in
             ("a@example.com", "a@example.com", "bad", "b@example.com", "c@example.com")]
    assert tries == [201, 409, 422, 201, 429]
    r = open_site().post("/api/auth/login", json={"email": "a@example.com", "password": PW})
    assert r.status_code == 200         # people who have an account still get in


def test_no_code_is_made_where_none_is_needed(script, monkeypatch, capsys):
    monkeypatch.setattr(settings, "invite_only", False)
    monkeypatch.setattr(script.os, "environ", {})
    assert script.main(["invite"]) == 1
    assert "INVITE_ONLY" in capsys.readouterr().err
