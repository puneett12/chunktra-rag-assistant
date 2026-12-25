"""The agent loop with a scripted LLM: limits, evidence, permissions, approval."""

import json
from datetime import date

import pytest

from app.agent import review as R
from app.agent.progress import FileSaver
from app.config import settings
from app.ingestion.chunk import chunk_document
from app.ingestion.parse import ParsedDoc
from app.retrieval import search as search_mod
from app.retrieval import store
from app.users import User
from fakes import FakeCollection, unit

GUEST = User("guest", "Guest", ("public",))
HR = User("hr", "HR", ("public", "hr"))
BOARD = User("board", "Board", ("public", "board"))
TODAY = date(2026, 12, 24)

BASE = """1. TERM

1.1 This Agreement is entered into as of 4 March 2024.

1.2 The initial term is three (3) years, expiring on 14 February 2027.

1.3 It shall automatically renew for successive one-year terms unless either party gives
ninety (90) days written notice prior to the end of the term.

2. FEES

2.1 Annual fees shall increase by no more than three percent (3%).
"""
AMENDMENT = "1. CHANGE\n\n1.1 This Amendment is entered into as of 9 June 2025. Section 2.1 now reads: annual fees shall increase by no more than four percent (4%)."
OTHER = "1. FEES\n\n1.1 Annual fees shall increase by no more than nine percent (9%)."
QUOTES = {
    "start_date": ("entered into as of 4 March 2024", "4 March 2024"),
    "term_end": ("expiring on 14 February 2027", "14 February 2027"),
    "initial_term": ("The initial term is three (3) years", "3 years"),
    "auto_renews": ("shall automatically renew for successive one-year terms", "Yes"),
    "renewal_term": ("automatically renew for successive one-year terms", "one year"),
    "notice": ("ninety (90) days written notice prior to the end", "90 days"),
}


class Model:
    """Plays the LLM: scripted tool calls, then honest answers from the passages."""

    def __init__(self, calls=()):
        self.calls, self.thinking, self.seen = list(calls), 0, []
        self.email = "The contract needs a decision."

    def chat(self, messages, *, tools=None, schema=None, **_):
        if tools:
            self.thinking += 1
            self.seen.append(messages)
            if self.calls:
                name, args = self.calls.pop(0)
                return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}
            return {"content": "DONE"}
        text = " ".join(messages[1]["content"].split())
        keys = schema["properties"]["answers"]["items"]["properties"]["key"]["enum"]
        answers = [{"key": k, "quote": q, "answer": a} for k, (q, a) in QUOTES.items()
                   if k in keys and q in text]
        # an amendment has a date of its own, and an LLM will happily offer it
        if "start_date" in keys and "9 June 2025" in text:
            answers.append({"key": "start_date", "answer": "9 June 2025",
                            "quote": "entered into as of 9 June 2025"})
        for n, w in [("3%", "three"), ("4%", "four"), ("9%", "nine")]:
            if "price_cap" in keys and f"{w} percent" in text:
                answers.append({"key": "price_cap", "answer": n,
                                "quote": f"shall increase by no more than {w} percent ({n})"})
        return {"content": json.dumps({"answers": answers})}

    def complete(self, system, user, **_):
        return self.email


@pytest.fixture
def world(monkeypatch, tmp_path):
    col = FakeCollection()
    monkeypatch.setattr(store, "collection", lambda: col)
    monkeypatch.setattr(settings, "index_dir", str(tmp_path / "index"))
    (tmp_path / "index").mkdir()
    monkeypatch.setattr(settings, "reviews_dir", str(tmp_path / "reviews"))
    monkeypatch.setattr(settings, "outbox_dir", str(tmp_path / "outbox"))
    for cache in ("_vector_cache", "_bm25_cache", "_doc_sizes"):
        monkeypatch.setattr(store, cache, None)
    chunks = []
    for doc_id, text, tag in [("acme-supply", BASE, "public"), ("acme-supply-amendment-1", AMENDMENT, "public"),
                              ("zeta-other", OTHER, "public"), ("payroll-deal", BASE, "hr")]:
        doc = ParsedDoc(doc_id=doc_id, title=doc_id.replace("-", " "), text=text,
                        source_path=f"/raw/{doc_id}.txt")
        chunks += chunk_document(doc, size=5000, overlap=30, access_tags=[tag])
    store.add_chunks(chunks, [unit([1, i / 100]) for i in range(len(chunks))])
    store.build_bm25(chunks)
    monkeypatch.setattr(search_mod, "embed_query", lambda q: unit([1, 0]))
    monkeypatch.setattr(search_mod, "rerank", lambda q, ps: [1.0] * len(ps))

    def use(*calls):
        model = Model(calls)
        monkeypatch.setattr(R.llm, "chat", model.chat)
        monkeypatch.setattr(R.llm, "complete", model.complete)
        return model
    use.outbox = tmp_path / "outbox"
    use.reviews = tmp_path / "reviews"
    return use


READ = ("search_documents", {"query": "term", "document_id": "acme-supply"})
READ_AMENDMENT = ("search_documents", {"query": "fees", "document_id": "acme-supply-amendment-1"})
APPROVE = {"email": {"action": "approve"}, "reminder": {"action": "approve"}}


def _log(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


# --- investigating -----------------------------------------------------------

def test_a_thorough_agent_needs_no_checklist(world):
    world(READ, READ_AMENDMENT)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert {s["by"] for s in r["steps"]} == {"agent"} and r["helped"] == []
    assert len(r["alone"]) == 7
    assert r["facts"]["price_cap"]["value"] == 4.0      # the amendment wins
    assert r["facts"]["price_cap"]["doc_id"] == "acme-supply-amendment-1"
    assert r["facts"]["notice"]["section"] == "1.3"
    assert r["facts"]["start_date"]["value"] == "2024-03-04"    # not the amendment's own date
    assert r["assessment"]["deadline"] == "2026-11-16"


def test_the_checklist_fills_gaps_and_says_so(world):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    assert r["alone"] == [] and len(r["helped"]) == 7
    assert {s["by"] for s in r["steps"]} == {"checklist"}


def test_an_amendment_nobody_opened_is_still_checked(world):
    world(READ)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert r["facts"]["price_cap"]["value"] == 4.0
    assert r["helped"] == ["price_cap"] and "price_cap" not in r["alone"]


def test_the_step_limit_holds(world, monkeypatch):
    monkeypatch.setattr(settings, "agent_max_steps", 4)
    model = world(*[("search_documents", {"query": f"q{i}"}) for i in range(50)])
    monkeypatch.setattr(R, "MAX_IDLE", 99)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert model.thinking == 4 and sum(s["by"] == "agent" for s in r["steps"]) == 4


def test_an_agent_that_repeats_itself_is_told_and_then_stopped(world):
    model = world(*[READ] * 50)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert sum(s["by"] == "agent" for s in r["steps"]) == 4      # one useful search, three repeats
    replies = [m["content"] for m in model.seen[-1] if m["role"] == "tool"]
    assert replies[0] != R.NOTHING_NEW and replies[1:] == [R.NOTHING_NEW] * 2


def test_something_new_in_between_starts_the_count_again(world):
    world(READ, READ, READ, READ_AMENDMENT, READ, READ, READ_AMENDMENT, READ_AMENDMENT)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert sum(s["by"] == "agent" for s in r["steps"]) == 7


def test_the_checklist_reads_the_opening_for_the_start_date(world, monkeypatch, audit_file):
    world()
    monkeypatch.setattr(search_mod, "search", lambda *a, **k: [])
    monkeypatch.setattr("app.agent.tools.search", lambda *a, **k: [])       # searches find nothing
    r = R.start(GUEST, "acme-supply", TODAY)
    assert r["facts"]["start_date"]["value"] == "2024-03-04"
    assert "agent read" in {e["action"] for e in _log(audit_file)}


def test_renewal_missed_by_the_llm_is_taken_from_the_notice_sentence(world, monkeypatch):
    world(READ, READ_AMENDMENT)
    monkeypatch.setitem(QUOTES, "auto_renews", ("not in the contract at all", "Yes"))
    r = R.start(GUEST, "acme-supply", TODAY)
    assert r["facts"]["auto_renews"]["value"] is True and "auto_renews" in r["alone"]


def test_the_agent_gets_exactly_one_reminder(world):
    model = world()
    R.start(GUEST, "acme-supply", TODAY)
    assert model.thinking == 2
    assert sum(m["content"] == R.CHECK_AGAIN for m in model.seen[-1]) == 1


def test_other_contracts_are_never_evidence(world):
    world(("search_documents", {"query": "fees", "document_id": "zeta-other"}), READ, READ_AMENDMENT)
    r = R.start(GUEST, "acme-supply", TODAY)
    assert {f["doc_id"] for f in r["facts"].values()} == {"acme-supply", "acme-supply-amendment-1"}


def test_bad_tool_calls_do_not_stop_the_review(world):
    model = world(("send_email", {"to": "x"}), ("search_documents", {}), ("read_section", "12"), READ)
    r = R.start(GUEST, "acme-supply", TODAY)
    replies = [m["content"] for m in model.seen[-1] if m["role"] == "tool"]
    assert "no tool called 'send_email'" in replies[0] and "not valid" in replies[1]
    assert r["status"] == "waiting" and "auto_renews" in r["alone"]


def test_long_conversations_lose_the_oldest_results_first():
    msgs = [{"role": "system", "content": "goal"}] + [
        {"role": "tool", "content": c * 20000} for c in "abc"]
    fitted = R._fit(msgs)
    assert [len(m["content"]) for m in fitted] == [4, 24, 24, 20000]
    assert len(msgs[1]["content"]) == 20000


def test_a_malformed_answer_proves_nothing(world, monkeypatch):
    monkeypatch.setattr(R.llm, "chat", lambda *a, **k: {"content": '{"answers": [{"key": "no'})
    assert R.extract_facts([{"doc_id": "d", "section": "1", "text": BASE}], ["notice"]) == {}


# --- drafts ------------------------------------------------------------------

@pytest.mark.parametrize("body", ["The fee is 12%.", "It ends on 1 May 2031.", "Dear [name], hello.",
                                  "Expect 7 calls.", ""])
def test_an_email_with_anything_invented_is_replaced(world, body):
    world().email = body
    email = R.start(GUEST, "acme-supply", TODAY)["drafts"][0]["body"]
    assert "16 November 2026" in email and (not body or body not in email)


def test_drafts_name_the_right_reader_and_date(world):
    world().email = "It ends on 14 February 2027 and may rise 4%."
    email, reminder = R.start(GUEST, "acme-supply", TODAY)["drafts"]
    assert email["body"] == "It ends on 14 February 2027 and may rise 4%."
    assert "Financial" in email["to"]
    assert reminder["date"] == "2027-11-09" and "16 November 2027" in reminder["body"]


# --- the stop ----------------------------------------------------------------

def test_nothing_is_saved_before_a_decision(world):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    assert r["status"] == "waiting" and r["saved"] is None and not world.outbox.exists()


def test_a_decision_can_come_after_a_restart(world, audit_file):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    # every call below reads the review back from disk, as a new process would
    done = R.decide(GUEST, r["review_id"], {
        "email": {"action": "edit", "body": "My words"}, "reminder": {"action": "reject"}})
    assert done["status"] == "done"
    files = list(world.outbox.iterdir())
    assert [f.name for f in files] == [f"{r['review_id']}-email.txt"] and done["saved"] == [files[0].name]
    assert "My words" in files[0].read_text() and "needs a decision" not in files[0].read_text()
    assert files[0].stat().st_mode & 0o077 == 0
    assert [e["action"] for e in _log(audit_file)][-2:] == ["draft edit", "draft reject"]
    assert "My words" not in audit_file.read_text()


def test_an_approved_reminder_is_a_calendar_file(world):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    R.decide(GUEST, r["review_id"], APPROVE)
    ics = (world.outbox / f"{r['review_id']}-reminder.ics").read_bytes().decode()
    assert "DTSTART;VALUE=DATE:20271109\r\n" in ics and ics.endswith("END:VCALENDAR\r\n")
    day = {"kind": "reminder", "date": "2027-01-01", "title": "a, b", "body": "x\nEND:VEVENT"}
    assert "\nEND:VEVENT\r\nEND:VEVENT" not in R.as_file(day, R.datetime(2026, 1, 1))[1]


@pytest.mark.parametrize("decisions", [
    {}, {"email": {"action": "approve"}}, {**APPROVE, "x": {"action": "approve"}},
    {**APPROVE, "email": {"action": "send"}}, {**APPROVE, "email": {"action": "edit", "body": " "}}])
def test_every_draft_needs_a_valid_decision(world, decisions):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    with pytest.raises(R.ReviewError):
        R.decide(GUEST, r["review_id"], decisions)
    assert not world.outbox.exists()
    assert R.open_review(GUEST, r["review_id"])["status"] == "waiting"


def test_a_decision_cannot_be_made_twice(world):
    world()
    r = R.start(GUEST, "acme-supply", TODAY)
    R.decide(GUEST, r["review_id"], APPROVE)
    with pytest.raises(R.ReviewError, match="not waiting"):
        R.decide(GUEST, r["review_id"], APPROVE)


# --- permissions -------------------------------------------------------------

def test_a_hidden_contract_cannot_be_reviewed(world):
    world()
    with pytest.raises(R.ReviewError) as hidden:
        R.start(GUEST, "payroll-deal", TODAY)
    with pytest.raises(R.ReviewError) as missing:
        R.start(GUEST, "nothing-here", TODAY)
    assert str(hidden.value).replace("payroll-deal", "X") == str(missing.value).replace("nothing-here", "X")
    assert R.start(HR, "payroll-deal", TODAY)["status"] == "waiting"


def test_a_review_belongs_to_the_user_who_started_it(world):
    world()
    rid = R.start(HR, "payroll-deal", TODAY)["review_id"]
    for call in (lambda u: R.open_review(u, rid), lambda u: R.decide(u, rid, APPROVE)):
        for other in (GUEST, BOARD):
            with pytest.raises(R.ReviewError, match="No review with the id"):
                call(other)
    shared = R.start(GUEST, "acme-supply", TODAY)["review_id"]      # HR sees this contract too
    with pytest.raises(R.ReviewError, match="No review with the id"):
        R.open_review(HR, shared)
    demoted = User("hr", "HR", ("public",))     # lost access since
    with pytest.raises(R.ReviewError, match="No review with the id"):
        R.open_review(demoted, rid)


def test_saved_reviews_are_private_files_and_ids_cannot_escape(world):
    world()
    rid = R.start(GUEST, "acme-supply", TODAY)["review_id"]
    path = world.reviews / f"{rid}.review"
    assert path.stat().st_mode & 0o077 == 0
    (world.reviews.parent / f"{rid}.review").write_bytes(path.read_bytes())
    assert FileSaver(world.reviews).load("../" + rid) is False
    with pytest.raises(R.ReviewError):
        R.open_review(GUEST, "0" * 12)


def test_amendments_are_matched_by_party(world):
    names = {d: d for d in ["abc-company-msa", "abc-company-amendment-2", "abc-industries-amendment-1",
                            "zeta-amendment", "abc-company-policy"]}
    assert R.related_amendments("abc-company-msa", names) == ["abc-company-amendment-2"]
