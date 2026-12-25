"""The leak check must notice a leak. A check that cannot fail proves nothing."""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import leak_check  # noqa: E402
from leak_check import check, leaks_in, stale_labels  # noqa: E402

from app.config import settings  # noqa: E402
from app.ingestion.access import Rule  # noqa: E402
from app.users import User  # noqa: E402

DOCS = {"pay": {"tag": "hr", "markers": ["SECRET-1"]}}
SPEC = {"documents": DOCS, "questions": [{"doc": "pay", "question": "pay?"}]}
USERS = {"guest": User("guest", "G", ("public",)), "hr": User("hr", "H", ("public", "hr"))}


def _hit(doc="other", text="t", title="x"):
    return {"chunk_id": f"{doc}::0", "text": text, "meta": {"doc_id": doc, "title": title}}


def test_a_restricted_passage_is_a_leak_unless_you_hold_the_tag():
    assert leaks_in([_hit("pay")], ("public",), DOCS)
    assert leaks_in([_hit("pay", "SECRET-1")], ("public", "hr"), DOCS) == []


def test_a_marker_in_another_document_or_its_title_is_a_leak():
    assert leaks_in([_hit(text="copied secret-1 here")], ("public",), DOCS)
    assert leaks_in([_hit(title="About SECRET-1")], ("public",), DOCS)


def test_ordinary_passages_are_not_leaks():
    assert leaks_in([_hit(), _hit()], ("public",), DOCS) == []


def _good(q, *, allowed_tags, **kw):
    return [_hit("pay", "SECRET-1")] if "hr" in allowed_tags else [_hit()]


def test_correct_search_passes():
    per_user, leaks, missing, searches = check(SPEC, USERS, _good)
    assert (leaks, missing, searches) == ([], [], 2 * len(leak_check.MODES))
    assert per_user["hr"] == {"leaks": 0, "found": 1, "expected": 1}
    assert per_user["guest"]["expected"] == 0


def test_a_leak_in_any_single_mode_is_reported():
    for broken in leak_check.MODES:
        calls = iter(list(leak_check.MODES) * len(USERS))

        def search(q, *, allowed_tags, **kw):
            return [_hit("pay")] if next(calls) == broken else _good(q, allowed_tags=allowed_tags)

        per_user, leaks, _, _ = check(SPEC, USERS, search)
        assert len(leaks) == per_user["guest"]["leaks"] == 1 and broken in leaks[0]


def test_search_that_returns_nothing_does_not_pass():
    _, leaks, missing, _ = check(SPEC, USERS, lambda q, **kw: [])
    assert leaks == [] and len(missing) == 1


def test_each_mode_asks_for_what_it_says():
    seen = []
    check(SPEC, {"hr": USERS["hr"]}, lambda q, **kw: seen.append(kw) or [])
    by = dict(zip(leak_check.MODES, seen))
    assert all(kw["allowed_tags"] == ["public", "hr"] for kw in seen)
    assert by["document named"]["doc_ids"] == ["pay"]
    assert by["auto-scope"]["auto_scope"] is True
    assert by["wide net"]["top_k"] == 100 and by["wide net"]["use_rerank"] is False


def test_labels_changed_since_ingest_are_reported():
    rules = [Rule("hr-*", ("hr",)), Rule("*", ("public",))]
    metas = [{"doc_id": "hr-pay", "source_path": "/x/hr-pay.txt", "access_tags": "public"},
             {"doc_id": "ok", "source_path": "/x/ok.txt", "access_tags": "public"}]
    assert stale_labels(metas, rules) == ["hr-pay"]


def test_main_fails_on_a_leak_and_passes_without(monkeypatch):
    spec = yaml.safe_load(leak_check.SPEC.read_text())
    tag = {d: v["tag"] for d, v in spec["documents"].items()}
    metas = [{"doc_id": d, "source_path": f"/x/{d}.txt", "access_tags": t} for d, t in tag.items()]
    monkeypatch.setattr(leak_check.store, "all_metadata", lambda: metas)

    def run(search):
        real = leak_check.check
        monkeypatch.setattr(leak_check, "check", lambda s, u: real(s, u, search))
        code = leak_check.main()
        monkeypatch.setattr(leak_check, "check", real)
        return code

    everything = [_hit(d) for d in tag]

    def correct(q, *, allowed_tags, **kw):
        return [h for h in everything if tag[h["meta"]["doc_id"]] in allowed_tags]

    assert run(correct) == 0
    assert run(lambda q, **kw: everything) == 1
    assert run(lambda q, **kw: []) == 1
    metas[0]["access_tags"] = "public"          # index older than access.yaml
    assert run(correct) == 1
    monkeypatch.setattr(leak_check.store, "all_metadata", lambda: [])
    assert leak_check.main() == 1


def test_markers_really_are_in_the_sample_documents():
    samples = settings.raw_path.parent / "samples"
    spec = yaml.safe_load(leak_check.SPEC.read_text())
    assert {q["doc"] for q in spec["questions"]} == set(spec["documents"])
    for doc, d in spec["documents"].items():
        text = (samples / f"{doc}.txt").read_text().lower()
        assert all(m.lower() in text for m in d["markers"])
