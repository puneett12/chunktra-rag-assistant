#!/usr/bin/env python3
"""How well does the renewal agent read contracts it was not built around?

Runs the real agent, with the real LLM, on the 10 contracts in
renewal_answers.yaml and compares 7 facts each with the known answers:

  correct   the right value, or rightly "not found"
  missed    the contract says it, the agent said "not found"
  wrong     a value that is not right. The worst kind: somebody might act on it

Targets, set before the first run: at least 70% correct, at most 5% wrong.

Takes 20 to 40 minutes. Reviews, drafts and the audit log go to a temporary
folder. The email is not written, because it is not scored.

  .venv/bin/python eval/agent_eval.py                     run and score
  .venv/bin/python eval/agent_eval.py --answers eval/renewal_answers_2.yaml    the fresh set
  .venv/bin/python eval/agent_eval.py --only neon         contracts whose id contains this
  .venv/bin/python eval/agent_eval.py --score FILE.json   score an earlier run again
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from app.agent import review  # noqa: E402
from app.agent.assess import words  # noqa: E402
from app.agent.facts import FACTS, flat  # noqa: E402
from app.config import settings  # noqa: E402
from app.retrieval import store  # noqa: E402
from app.users import find_user, load_users  # noqa: E402

ANSWERS = Path(__file__).parent / "renewal_answers.yaml"
RESULTS = Path(__file__).parent / "results"
KEYS = [f.key for f in FACTS]
MIN_CORRECT, MAX_WRONG = 0.70, 0.05
TODAY = date(2026, 12, 24)


def comparable(value) -> str:
    """One spelling for the same value: 12 months is 1 year, 2 weeks is 14 days."""
    if isinstance(value, dict):
        n, unit = value["n"], value["unit"]
    elif m := re.fullmatch(r"(\d+) ((?:business )?(?:day|week|month|year))s?", str(value)):
        n, unit = int(m[1]), m[2]
    elif value is True or isinstance(value, date):
        return str(value)
    elif isinstance(value, float) or str(value).endswith("%"):
        return f"{float(str(value).rstrip('%')):g}%"
    else:
        return str(value)
    if unit == "year":
        n, unit = n * 12, "month"
    if unit == "week":
        n, unit = n * 7, "day"
    return f"{n} {unit}"


def verdict(answer, got) -> str:
    """`answer` is "none" or [value or list of values, quote]; `got` is None if not found."""
    if answer == "none":
        return "correct" if got is None else "wrong"
    if got is None:
        return "missed"
    allowed = answer[0] if isinstance(answer[0], list) else [answer[0]]
    return "correct" if comparable(got) in map(comparable, allowed) else "wrong"


def load_answers(path: Path = ANSWERS) -> list[dict]:
    contracts = yaml.safe_load(path.read_text(encoding="utf-8"))["contracts"]
    for c in contracts:
        if set(c) != {"id", *KEYS}:
            raise ValueError(f"{c['id']}: needs exactly these answers: {', '.join(KEYS)}")
    return contracts


def check_quotes(contracts: list[dict], tags: list[str]) -> list[str]:
    """Answers whose quote is not in the indexed contract or its amendments."""
    visible, bad = store.visible_documents(allowed_tags=tags), []
    for c in contracts:
        docs = [c["id"], *review.related_amendments(c["id"], visible)]
        text = " ".join(flat(store.document_text(d, allowed_tags=tags)) for d in docs).lower()
        bad += [f"{c['id']}: {k}" for k in KEYS
                if c[k] != "none" and flat(c[k][1]).lower() not in text]
    return bad


def score(contracts: list[dict], runs: dict[str, dict]) -> list[dict]:
    """One row per fact. A contract whose review failed counts as nothing found."""
    rows = []
    for c in contracts:
        run = runs.get(c["id"]) or {}
        for k in KEYS:
            got = (run.get("facts") or {}).get(k)
            rows.append({
                "id": c["id"], "fact": k, "verdict": verdict(c[k], got and got["value"]),
                "expected": c[k] if c[k] == "none" else c[k][0], "got": got and words(got["value"]),
                "quote": got and got["quote"], "stated": c[k] != "none",
                "by": None if got is None else
                "checklist" if k in (run.get("helped") or []) else "agent"})
    return rows


def report(rows: list[dict]) -> bool:
    count = lambda v, rs=rows: sum(r["verdict"] == v for r in rs)  # noqa: E731
    n = len(rows)
    print(f"\n{'contract':<34}{'correct':>8}{'missed':>8}{'wrong':>7}")
    for i in dict.fromkeys(r["id"] for r in rows):
        rs = [r for r in rows if r["id"] == i]
        print(f"{i[:32]:<34}{count('correct', rs):>8}{count('missed', rs):>8}{count('wrong', rs):>7}")
    print(f"\n{'fact':<34}{'correct':>8}{'missed':>8}{'wrong':>7}")
    for f in FACTS:
        rs = [r for r in rows if r["fact"] == f.key]
        print(f"{f.label:<34}{count('correct', rs):>8}{count('missed', rs):>8}{count('wrong', rs):>7}")
    for v in ("wrong", "missed"):
        for r in (r for r in rows if r["verdict"] == v):
            print(f"\n{v.upper()} {r['fact']} | {r['id'][:40]}\n  expected {r['expected']}, got {r['got']}"
                  + (f" ({r['by']})\n  from: {r['quote'][:300]}" if r["quote"] else ""))
    stated = [r for r in rows if r["stated"]]
    right = [r for r in stated if r["verdict"] == "correct"]
    alone = sum(r["by"] == "agent" for r in right)
    print(f"\nCorrect: {count('correct')}/{n} ({count('correct') / n:.1%})   "
          f"Missed: {count('missed')}   Wrong: {count('wrong')} ({count('wrong') / n:.1%})")
    print(f"Of {len(stated)} facts the contracts state: {len(right)} right, "
          f"{alone} by the agent alone, {len(right) - alone} with the checklist")
    ok = count("correct") / n >= MIN_CORRECT and count("wrong") / n <= MAX_WRONG
    print(f"Targets (at least {MIN_CORRECT:.0%} correct, at most {MAX_WRONG:.0%} wrong): "
          + ("met" if ok else "NOT met"))
    return ok


def run_all(contracts: list[dict], user, out: Path) -> dict[str, dict]:
    runs: dict[str, dict] = {}
    review.llm.complete = lambda *a, **k: ""      # the email: falls back to the template
    with tempfile.TemporaryDirectory() as tmp:
        settings.reviews_dir, settings.outbox_dir = f"{tmp}/reviews", f"{tmp}/outbox"
        settings.audit_file = f"{tmp}/audit.jsonl"
        for i, c in enumerate(contracts, 1):
            t = time.time()
            try:
                r = review.start(user, c["id"], today=TODAY)
                runs[c["id"]] = {k: r[k] for k in ("facts", "alone", "helped", "steps")}
            except Exception as e:     # one bad contract must not lose the others
                runs[c["id"]] = {"error": f"{type(e).__name__}: {e}"}
            runs[c["id"]]["seconds"] = round(time.time() - t)
            out.write_text(json.dumps(runs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"[{i}/{len(contracts)}] {c['id'][:50]}: {runs[c['id']]['seconds']} s "
                  + runs[c["id"]].get("error", ""), flush=True)
    return runs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--answers", type=Path, default=ANSWERS)
    ap.add_argument("--score", type=Path)
    a = ap.parse_args()
    user = find_user(load_users(settings.users_path), None)
    contracts = [c for c in load_answers(a.answers) if a.only.lower() in c["id"].lower()]
    if a.score:
        runs = json.loads(a.score.read_text(encoding="utf-8"))
        contracts = [c for c in contracts if c["id"] in runs]
    else:
        bad = check_quotes(contracts, list(user.tags))
        if bad:
            print("These quotes are not in the indexed contracts:\n  " + "\n  ".join(bad))
            return 2
        RESULTS.mkdir(exist_ok=True)
        out = RESULTS / f"agent-{time.strftime('%Y%m%d-%H%M')}.json"
        runs = run_all(contracts, user, out)
        print(f"Saved to {out}")
    if not contracts:
        print("No contract matches.")
        return 2
    return 0 if report(score(contracts, runs)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
