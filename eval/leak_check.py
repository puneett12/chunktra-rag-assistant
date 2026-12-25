#!/usr/bin/env python3
"""Does restricted text ever reach someone who may not see it? Must be 0.

The unit tests prove the filters work on a tiny made-up index. This asks the
REAL index, so it also catches a mislabelled document or an index built before
the access rules changed.

Every demo user asks every question in questions_restricted.yaml through every
search mode. Two results matter, and either one failing fails the check:
  leaks  -- restricted passages returned to a user without the tag. Must be 0.
  found  -- users WITH the tag get the document in their top 5. A search that
            returned nothing would leak nothing, and be useless.

Usage:
  .venv/bin/python eval/leak_check.py        # exit code 0 = passed
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from app.config import settings  # noqa: E402
from app.ingestion.access import labels_for, load_rules  # noqa: E402
from app.retrieval import store  # noqa: E402
from app.retrieval.search import search  # noqa: E402
from app.users import load_users  # noqa: E402

SPEC = Path(__file__).parent / "questions_restricted.yaml"
WIDE = 100

# Without the reranker and with top_k = candidates, search returns every passage
# that would have reached the reranker: a wider net than the 5 a user sees.
MODES = {
    "as users search": {"top_k": 5},
    "wide net": {"top_k": WIDE, "candidates": WIDE, "use_rerank": False},
    "auto-scope": {"top_k": WIDE, "candidates": WIDE, "use_rerank": False, "auto_scope": True},
    "document named": {"top_k": WIDE, "candidates": WIDE, "use_rerank": False},
}


def leaks_in(hits: list[dict], tags: tuple[str, ...], documents: dict) -> list[str]:
    """Why each hit should not have been shown to a holder of `tags`."""
    found = []
    for h in hits:
        # everything a user could see of a hit, not only its text
        shown = f"{h['text']} {h['meta']}".lower()
        for doc, d in documents.items():
            if d["tag"] in tags:
                continue
            if h["meta"].get("doc_id") == doc:
                found.append(f"{h['chunk_id']}: passage from {doc}")
            elif marker := next((m for m in d["markers"] if m.lower() in shown), None):
                found.append(f"{h['chunk_id']}: contains {marker!r} from {doc}")
    return found


def stale_labels(metas: list[dict], rules: list) -> list[str]:
    """Documents whose tags in the index differ from data/access.yaml today."""
    return sorted({m["doc_id"] for m in metas
                   if set(str(m.get("access_tags", "")).split(","))
                   != set(labels_for(m["source_path"], rules))})


def check(spec: dict, users: dict, search_fn=search) -> tuple[dict, list[str], list[str], int]:
    """Run every user, question and mode. Returns (per user, leaks, not found, searches)."""
    per_user = {uid: {"leaks": 0, "found": 0, "expected": 0} for uid in users}
    leaks, missing, searches = [], [], 0
    for uid, user in users.items():
        for q in spec["questions"]:
            may_see = spec["documents"][q["doc"]]["tag"] in user.tags
            for mode, options in MODES.items():
                scope = {"doc_ids": [q["doc"]]} if mode == "document named" else {}
                hits = search_fn(q["question"], allowed_tags=list(user.tags), **options, **scope)
                searches += 1
                bad = leaks_in(hits, user.tags, spec["documents"])
                per_user[uid]["leaks"] += len(bad)
                leaks += [f"{uid}, {mode}, {q['question']!r}: {b}" for b in bad]
                if mode == "as users search" and may_see:
                    per_user[uid]["expected"] += 1
                    if any(h["meta"].get("doc_id") == q["doc"] for h in hits):
                        per_user[uid]["found"] += 1
                    else:
                        missing.append(f"{uid}: {q['question']!r} did not find {q['doc']}")
    return per_user, leaks, missing, searches


def main() -> int:
    spec = yaml.safe_load(SPEC.read_text())
    users = load_users(settings.users_path)
    metas = store.all_metadata()
    absent = sorted(set(spec["documents"]) - {m["doc_id"] for m in metas})
    if absent:
        print(f"Not in the index: {', '.join(absent)}")
        print("Copy data/samples/*.txt into data/raw/ and run: make ingest")
        return 1
    stale = stale_labels(metas, load_rules(settings.access_path))

    print(f"Leak check: {len(users)} users x {len(spec['questions'])} questions "
          f"x {len(MODES)} search modes\n")
    per_user, leaks, missing, searches = check(spec, users)
    print(f"\n  {'user':<8} {'sees':<20} {'leaks':>6} {'own documents found':>21}")
    print(f"  {'-' * 58}")
    for uid, r in per_user.items():
        found = f"{r['found']}/{r['expected']}" if r["expected"] else "-"
        print(f"  {uid:<8} {', '.join(users[uid].tags):<20} {r['leaks']:>6} {found:>21}")

    for title, lines in [("LEAKS", leaks), ("NOT FOUND", missing),
                         ("LABELS OUT OF DATE, run make ingest", stale)]:
        if lines:
            print(f"\n  {title} ({len(lines)}):")
            for line in lines[:20]:
                print(f"    {line}")
    ok = not (leaks or missing or stale)
    print(f"\n  {'PASSED' if ok else 'FAILED'}: {len(leaks)} leaks in {searches} searches")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
