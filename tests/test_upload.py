"""Uploads: admins only, visible to exactly who was chosen, and all or nothing."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

import pytest

from app import accounts, main
from app.config import settings
from app.generation import answer
from app.ingestion import upload
from app.ingestion.access import UNLABELLED, Rule, labels_for
from app.ingestion.chunk import chunk_document
from app.ingestion.parse import ParsedDoc
from app.retrieval import store
from app.users import User
from fakes import unit
from tests.test_login import SITE, browser, sign_up

ADMIN = User("a", "Ada", ("public", "hr", "board"))
TEXT = b"1. Parking\n\nThe zebra garage closes at nine in the evening on weekdays."


def seed(doc_id="old-file", tags=("public",)):
    doc = ParsedDoc(doc_id, doc_id, "2. Lunch\n\nThe canteen opens at noon every day.", "x")
    (one,) = chunk_document(doc, access_tags=list(tags))
    # three passages: with fewer, no word is rare enough to score
    return [one, *(replace(one, chunk_id=f"{doc_id}::{n}", text=f"Page {n}.") for n in ("a", "b"))]


@pytest.fixture
def login(monkeypatch):
    """Login on. Not test_login's fixture: that one replaces visible_documents."""
    monkeypatch.setattr(settings, "require_login", True)
    monkeypatch.setattr(settings, "site_url", SITE)
    accounts._tries.clear()


def member(email, role):
    b = browser()
    uid = sign_up(b, email).json()["user"]["id"]
    accounts.set_role(email, role)
    return b, uid


@pytest.fixture(autouse=True)
def index(monkeypatch, tmp_path):
    """A real index and raw folder, both temporary."""
    monkeypatch.setattr(settings, "raw_dir", str(tmp_path / "raw"))
    monkeypatch.setattr(settings, "index_dir", str(tmp_path / "index"))
    (tmp_path / "raw").mkdir()
    for name in ("_vector_cache", "_bm25_cache", "_doc_sizes"):
        monkeypatch.setattr(store, name, None)
    monkeypatch.setattr(upload, "embed_passages", lambda texts: [unit([1, 0]) for _ in texts])
    chunks = seed()
    store.add_chunks(chunks, [unit([0, 1]) for _ in chunks])
    store.build_bm25(chunks)
    return tmp_path


def found(tags, words="zebra garage"):
    """The documents a search returns, through each index."""
    v = store.vector_search(unit([1, 0]), 9, allowed_tags=tags)
    k = store.bm25_search(words, 9, allowed_tags=tags)
    return {h["meta"]["doc_id"] for h in v if h["vector_score"] > 0.5}, {h["meta"]["doc_id"] for h in k}


def send(b, name="parking.txt", access="hr", data=TEXT, **headers):
    return b.post("/documents", content=data,
                  headers={"X-File-Name": quote(name), "X-File-Access": access, **headers})


def files(index):
    return sorted(str(p.relative_to(index / "raw")) for p in (index / "raw").rglob("*") if p.is_file())


# --- who may upload -----------------------------------------------------------

def test_only_admins_may_upload(login, index):
    assert send(browser()).status_code == 401
    for role in ("guest", "hr", "board"):
        b, _ = member(f"{role}@example.com", role)
        assert send(b).status_code == 403
    assert files(index) == [] and store.document_ids() == {"old-file"}
    b, _ = member("ada@example.com", "admin")
    assert send(b, Origin="https://evil.example").status_code == 403
    r = send(b)
    assert r.status_code == 201 and r.json()["document"] == {"id": "parking", "title": "parking"}
    assert send(b).status_code == 409


def test_with_login_off_nobody_can_upload(index):
    assert send(browser(), **{"X-User": "admin"}).status_code == 404
    assert files(index) == []


# --- who sees it --------------------------------------------------------------

def test_found_at_once_but_only_by_the_people_chosen(index):
    assert found(["hr"]) == (set(), set())      # the old index is in memory now
    store.doc_sizes()
    upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert found(["hr"]) == ({"parking"}, {"parking"})
    assert found(["public", "board"]) == (set(), set())
    assert "parking" not in store.visible_documents(allowed_tags=["public", "board"])
    assert store.doc_sizes()["parking"] == 1
    # the documents from before are still there, in both
    assert "old-file" in store.visible_documents(allowed_tags=["public"])
    assert found(["public"], "canteen")[1] == {"old-file"}


def test_a_rebuild_keeps_the_choice(index):
    everyone = [Rule("*", ("public",))]
    upload.add(ADMIN, "salaries.txt", TEXT, "hr")
    (path,) = (index / "raw").rglob("salaries.txt")
    assert labels_for(path, everyone) == ["hr"]
    row = [m for m in store.all_metadata() if m["doc_id"] == "salaries"]
    assert len(row) == 2 and all(m["source_path"] == str(path) and m["access_tags"] == "hr" for m in row)


def test_a_file_loose_in_the_uploads_folder_is_hidden():
    everyone = [Rule("*", ("public",))]
    raw = Path(settings.raw_dir)
    assert labels_for(raw / "uploads" / "pay.pdf", everyone) == [UNLABELLED]
    assert labels_for(raw / "uploads" / "hr" / "deeper" / "pay.pdf", everyone) == [UNLABELLED]
    assert labels_for(raw / "sub" / "pay.pdf", everyone) == ["public"]
    assert labels_for(Path("/uploads/project/other/pay.pdf"), everyone) == ["public"]


@pytest.mark.parametrize("access", ["", "unlabelled", "finance", "../public", "HR"])
def test_access_must_be_one_the_admin_holds(index, access):
    with pytest.raises(upload.UploadError, match="who can see"):
        upload.add(ADMIN, "parking.txt", TEXT, access)
    with pytest.raises(upload.UploadError, match="who can see"):
        upload.add(User("p", "P", ("public",)), "parking.txt", TEXT, "hr")
    assert files(index) == []


def test_an_earlier_no_answer_is_not_repeated(monkeypatch):
    monkeypatch.setattr(answer, "search", lambda q, **k: [])
    ask = lambda: answer.answer_question("When does the garage close?", allowed_tags=["hr"])  # noqa: E731
    ask()
    assert ask()["cached"] is True
    upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert ask()["cached"] is False


# --- names --------------------------------------------------------------------

@pytest.mark.parametrize("name, kept", [
    ("../../etc/pay.txt", "pay.txt"), ("C:\\files\\pay.txt", "pay.txt"), (".pay.txt", "pay.txt"),
    ("pay\n[1]<b>.TXT", "pay 1 b .TXT"), ("Résumé (2).txt", "Résumé (2).txt"),
])
def test_names_cannot_leave_the_folder(index, name, kept):
    upload.add(ADMIN, name, TEXT, "hr")
    assert files(index) == [f"uploads/hr/{kept}"]


@pytest.mark.parametrize("name, why", [
    ("run.exe", "Use a PDF"), ("noending", "Use a PDF"), (".txt", "Use a PDF"), ("pdf", "Use a PDF"),
    ("- -.txt", "simpler name"), ("a" * 200 + ".txt", "shorter"),
])
def test_unusable_names_are_refused(index, name, why):
    with pytest.raises(upload.UploadError, match=why):
        upload.add(ADMIN, name, TEXT, "hr")
    assert files(index) == []


def test_a_name_is_used_once(index):
    upload.add(ADMIN, "parking.txt", TEXT, "hr")
    (index / "raw" / "waiting.pdf").write_bytes(b"not indexed yet")
    for name in ("parking.txt", "PARKING.md", "old-file.txt", "waiting.txt"):
        with pytest.raises(upload.Clash, match="already"):
            upload.add(ADMIN, name, b"something else", "public")
    assert found(["public"]) == (set(), set())
    assert (index / "raw/uploads/hr/parking.txt").read_bytes() == TEXT


# --- all or nothing -----------------------------------------------------------

def test_a_file_without_text_is_refused_and_not_kept(index, audit_file):
    import fitz
    pdf = fitz.open()
    pdf.new_page()
    for name, data in (("scan.pdf", pdf.tobytes()), ("broken.pdf", b"nonsense"), ("empty.txt", b"  ")):
        with pytest.raises(upload.UploadError, match="No text"):
            upload.add(ADMIN, name, data, "hr")
    assert files(index) == [] and not audit_file.exists()


def test_a_failure_leaves_nothing_behind(index, monkeypatch):
    real = store._write_bm25

    def full(rows):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_write_bm25", full)
    with pytest.raises(OSError):
        upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert files(index) == [] and store.document_ids() == {"old-file"}
    monkeypatch.setattr(store, "_write_bm25", real)
    upload.add(ADMIN, "parking.txt", TEXT, "hr")       # and it can be tried again
    assert found(["hr"]) == ({"parking"}, {"parking"})


def test_no_record_no_document(index, monkeypatch):
    def broken(*a, **k):
        raise OSError("log is not writable")
    monkeypatch.setattr(upload.audit, "record", broken)
    with pytest.raises(OSError):
        upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert files(index) == [] and store.document_ids() == {"old-file"}


def test_a_missing_keyword_index_is_not_replaced_by_a_small_one(index):
    (index / "index" / store.BM25_FILE).unlink()
    with pytest.raises(store.IndexMissing):
        upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert files(index) == [] and not (index / "index" / store.BM25_FILE).exists()


def test_a_rebuild_by_another_program_is_not_undone(index):
    found(["public"])                       # this app has the old index in memory
    store_in_memory = store._bm25_cache
    store.build_bm25([*seed(), *seed("newer-file")])
    assert store._bm25_cache is store_in_memory
    upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert {r["meta"]["doc_id"] for r in store._read_bm25()["meta"]} == {"old-file", "newer-file", "parking"}


def test_the_first_document_needs_no_ingest(index, monkeypatch):
    monkeypatch.setattr(settings, "index_dir", str(index / "empty"))
    monkeypatch.setattr(store, "_vector_cache", None)
    monkeypatch.setattr(store, "_bm25_cache", None)
    upload.add(ADMIN, "parking.txt", TEXT, "hr")
    assert found(["hr"])[0] == {"parking"}


# --- limits and the log -------------------------------------------------------

def test_too_large_or_too_long(login, index, monkeypatch):
    b, _ = member("ada@example.com", "admin")
    monkeypatch.setattr(upload, "MAX_BYTES", 40)
    assert send(b).status_code == 413
    with pytest.raises(upload.TooLarge):
        upload.add(ADMIN, "parking.txt", TEXT, "hr")
    monkeypatch.setattr(upload, "MAX_BYTES", 4000)
    monkeypatch.setattr(upload, "MAX_PASSAGES", 0)
    assert send(b).status_code == 422
    assert files(index) == []


def test_reading_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(upload, "MAX_BYTES", 10)
    read = []

    class Endless:
        async def stream(self):
            for i in range(100):
                read.append(i)
                yield b"12345678"

    with pytest.raises(upload.TooLarge):
        asyncio.run(main.add_document(Endless(), None, "a.txt", "hr"))
    assert len(read) == 2


def test_one_at_a_time(index):
    with upload._one_at_a_time:
        with pytest.raises(upload.Clash, match="Another"):
            upload.add(ADMIN, "parking.txt", TEXT, "hr")
    with pytest.raises(upload.UploadError):
        upload.add(ADMIN, "empty.txt", b"", "hr")
    upload.add(ADMIN, "parking.txt", TEXT, "hr")    # a refusal does not block the next


def test_the_log_says_who_and_for_whom(login, audit_file):
    b, uid = member("ada@example.com", "admin")
    assert send(b, "Größe.txt", "board").status_code == 201
    entry = json.loads(audit_file.read_text().splitlines()[-1])
    assert (entry["user"], entry["action"]) == (uid, "upload")
    assert entry["question"] == "visible to: board" and entry["documents"] == ["Größe.txt"]
    assert "zebra" not in audit_file.read_text()
