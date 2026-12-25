"""Run a renewal review in the terminal.

    python -m app.agent abc-company-master-services-agreement --user guest
    python -m app.agent --resume <review id> --user guest
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from app.agent.assess import words
from app.agent.facts import FACTS
from app.agent.review import ReviewError, decide, open_review, start
from app.config import settings
from app.generation.llm import LLMUnavailable
from app.retrieval.store import IndexMissing
from app.users import UnknownUser, find_user, load_users

MARK = {"problem": "[!!]", "check": "[ ?]", "ok": "[ok]", "missing": "[--]"}


def show_step(step: dict) -> None:
    args = ", ".join(f"{k}={v!r}" for k, v in step["args"].items() if v) \
        if isinstance(step["args"], dict) else repr(step["args"])
    print(f"  {step['by']:<9} {step['tool']}({args})", flush=True)


def show(r: dict) -> None:
    print(f"\nRenewal review {r['review_id']}: {r['doc_id']} (today: {r['today']})\n")
    for f in FACTS:
        got = (r["facts"] or {}).get(f.key)
        by = "checklist" if f.key in (r["helped"] or []) else "agent"
        print(f"  {f.label:<24}" + (f"{words(got['value']):<20}{got['doc_id']}, section "
                                    f"{got['section']}  (found by {by})" if got else "not found"))
    print()
    for x in (r["assessment"] or {}).get("findings", []):
        print(f"  {MARK[x['level']]} {x['text']}" + (f" ({x['source']})" if x["source"] else ""))
    for d in r["drafts"] or []:
        when = f" on {d['date']}" if d.get("date") else ""
        to = f" to {d['to']}" if d.get("to") else ""
        print(f"\n--- draft {d['kind']}{to}{when}: {d['title']} ---\n{d['body']}")


def ask(drafts: list[dict]) -> dict:
    decisions = {}
    for d in drafts:
        while True:
            a = input(f"\n{d['kind']}: [a]pprove, [e]dit or [r]eject? ").strip().lower()[:1]
            if a in ("a", "r"):
                decisions[d["id"]] = {"action": "approve" if a == "a" else "reject"}
                break
            if a == "e":
                print("Type the new text. Finish with a line holding only a full stop.")
                lines = []
                while (line := input()) != ".":
                    lines.append(line)
                if "\n".join(lines).strip():
                    decisions[d["id"]] = {"action": "edit", "body": "\n".join(lines)}
                    break
    return decisions


def main() -> int:
    ap = argparse.ArgumentParser(description="Review a contract for renewal")
    ap.add_argument("document", nargs="?", help="the document's id")
    ap.add_argument("--resume", metavar="REVIEW_ID", help="open a saved review")
    ap.add_argument("--user", default="guest")
    ap.add_argument("--today", type=date.fromisoformat, help="pretend it is this date")
    a = ap.parse_args()
    if bool(a.document) == bool(a.resume):
        ap.error("give a document id, or --resume with a review id")
    try:
        user = find_user(load_users(settings.users_path), a.user)
        if a.resume:
            r = open_review(user, a.resume)
        else:
            print("Investigating (this takes a few minutes):")
            r = start(user, a.document, today=a.today, on_step=show_step)
        show(r)
        if r["status"] != "waiting":
            print(f"\nStatus: {r['status']}." + (f" {r['error']}" if r["error"] else ""))
            return 0
        try:
            decisions = ask(r["drafts"])
        except (EOFError, KeyboardInterrupt):
            print(f"\n\nNothing saved. The review is waiting: "
                  f"python -m app.agent --resume {r['review_id']} --user {user.id}")
            return 0
        done = decide(user, r["review_id"], decisions)
        print("\nSaved: " + (", ".join(str(settings.outbox_path / n) for n in done["saved"])
                             or "nothing") + "\nNothing was sent.")
        return 0
    except (ReviewError, LLMUnavailable, IndexMissing, UnknownUser) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
