#!/usr/bin/env python3
"""Build an evaluation set from CUAD's expert annotations.

For every CUAD contract in data/raw/, take the clauses lawyers highlighted for a
handful of standard questions (governing law, renewal, termination...) and turn
each into a retrieval test. The expected answer is the lawyers' highlight, not
something we wrote — which is the point.

Every question is checked against OUR OWN PDF parser before it's kept. If the
highlighted text didn't survive extraction, the question can't be scored fairly,
so it's dropped and counted. That count is reported as its own number: it
measures parsing quality, separately from retrieval quality.

Usage:
  .venv/bin/python eval/build_cuad_questions.py
  .venv/bin/python eval/build_cuad_questions.py --csv /path/to/master_clauses.csv
Then:
  .venv/bin/python eval/run_eval.py --questions eval/questions_cuad.yaml --quiet
"""

from __future__ import annotations

import argparse
import ast
import csv
import glob
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from app.config import settings  # noqa: E402
from app.ingestion.parse import parse  # noqa: E402
from run_eval import _norm  # noqa: E402  -- same normalisation the scorer uses

OUT = Path(__file__).parent / "questions_cuad.yaml"

# CUAD column -> question template. {doc} becomes something like
# "Cybergy Holdings Inc marketing affiliate agreement" — the way a person who
# works with these contracts would actually refer to one.
CATEGORIES = {
    "Governing Law": "Which state's or country's law governs the {doc}?",
    "Expiration Date": "When does the {doc} expire?",
    "Renewal Term": "Does the {doc} renew automatically, and for how long?",
    "Notice Period To Terminate Renewal": "How much notice is needed to stop the {doc} from renewing?",
    "Termination For Convenience": "Can either party terminate the {doc} for convenience?",
    "Anti-Assignment": "Can the {doc} be assigned to another party without consent?",
    "Cap On Liability": "Is liability capped under the {doc}?",
    "Insurance": "What insurance is required under the {doc}?",
}

WINDOW = 8  # consecutive words of the lawyers' highlight used as expect_text


def spans(cell: str) -> list[str]:
    """CUAD stores highlights as a Python list inside a string: "['...', '...']"."""
    if not cell or not cell.strip():
        return []
    try:
        val = ast.literal_eval(cell)
    except (ValueError, SyntaxError):
        return []
    if isinstance(val, str):
        val = [val]
    return [s for s in val if isinstance(s, str) and s.strip()]


def company(filename: str) -> str:
    """'CybergyHoldingsInc_2014...pdf' -> 'Cybergy Holdings Inc'."""
    head = re.split(r"[_\-]", filename)[0]
    head = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", head)
    return re.sub(r"\s+", " ", head.replace(",", " ")).strip()


def doc_phrase(row: dict) -> str:
    name = (row.get("Document Name-Answer") or "").strip().lower() or "agreement"
    if "agreement" not in name and "contract" not in name:
        name = f"{name} agreement"
    return f"{company(row['Filename'])} {name}"


def pick_window(span: str, haystack: str) -> str | None:
    """A run of the highlight that our parser actually preserved, or None.

    `haystack` must already be normalised. Short highlights (a bare date, a
    state name) are used whole; longer ones are scanned for the first 8-word
    run that appears verbatim in the extracted text.
    """
    words = _norm(span).split()
    if len(words) < 3:
        return None
    if len(words) <= WINDOW:
        cand = " ".join(words)
        return cand if cand in haystack else None
    for start in range(0, len(words) - WINDOW + 1, 3):
        cand = " ".join(words[start:start + WINDOW])
        if cand in haystack:
            return cand
    return None


def pick_windows(highlights: list[str], haystack: str) -> list[str]:
    """One window per highlighted clause, the first usable one leading.

    The first becomes the question's expect_text. The others are extra passages
    a search may return instead, so they must be a full WINDOW words: a short
    one ("the state of texas") could turn up in an unrelated clause and score a
    wrong passage as right.
    """
    found = [w for s in highlights if (w := pick_window(s, haystack))]
    extra = [w for w in found[1:] if len(w.split()) >= WINDOW]
    return list(dict.fromkeys(found[:1] + extra))


def find_csv(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.exists() else None
    found = glob.glob(os.path.expanduser("~/Downloads/cuad/**/master_clauses.csv"), recursive=True)
    return Path(found[0]) if found else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="path to CUAD master_clauses.csv")
    ap.add_argument("--max-per-category", type=int, default=0, help="0 means no limit")
    args = ap.parse_args()

    csv_path = find_csv(args.csv)
    if csv_path is None:
        print("Couldn't find master_clauses.csv. Pass it explicitly with --csv.")
        return 1

    with open(csv_path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    absent = [c for c in CATEGORIES if c not in rows[0]]
    if absent:
        print("warning: these columns aren't in the CSV and will be skipped:", absent)

    on_disk = {p.name.lower(): p for p in settings.raw_path.glob("*.pdf")}
    by_name = {r["Filename"].strip().lower(): r for r in rows}
    pairs = [(on_disk[k], by_name[k]) for k in sorted(on_disk) if k in by_name]
    unmatched = sorted(on_disk[k].name for k in on_disk if k not in by_name)

    questions: list[dict] = []
    stats: Counter = Counter()
    per_cat: Counter = Counter()

    for path, row in pairs:
        doc = parse(path)
        if doc is None:
            stats["unparseable"] += 1
            continue
        haystack = _norm(doc.text)
        phrase = doc_phrase(row)

        for col, template in CATEGORIES.items():
            if col not in row:
                continue
            if args.max_per_category and per_cat[col] >= args.max_per_category:
                continue
            highlights = spans(row[col])
            if not highlights:
                continue  # the lawyers found no such clause in this contract
            stats["annotated"] += 1

            usable = [s for s in highlights if len(_norm(s).split()) >= 3]
            if not usable:
                stats["too_short"] += 1
                continue
            windows = pick_windows(usable, haystack)
            if not windows:
                stats["lost"] += 1
                continue

            q = {
                "question": template.format(doc=phrase),
                "expect_doc": path.stem,
                "expect_text": windows[0],
                "category": col,
            }
            if windows[1:]:
                q["also_accept"] = windows[1:]
                stats["several"] += 1
            questions.append(q)
            per_cat[col] += 1

    scorable = stats["annotated"] - stats["too_short"]
    survived = len(questions)

    print(f"annotations:  {csv_path}")
    print(f"PDFs in data/raw: {len(on_disk)}   matched to annotations: {len(pairs)}   "
          f"unmatched: {len(unmatched)}")
    for name in unmatched[:5]:
        print(f"   unmatched: {name}")
    if stats["unparseable"]:
        print(f"   unparseable PDFs: {stats['unparseable']}")
    print()
    print(f"annotated clauses found:        {stats['annotated']}")
    print(f"  too short to test:            {stats['too_short']}")
    print(f"  lost in PDF extraction:       {stats['lost']}")
    if scorable:
        print(f"  extraction survival rate:     {survived / scorable:.1%}   "
              f"<- parsing quality, separate from retrieval")
    print(f"questions written:              {survived}")
    print(f"  with several accepted passages: {stats['several']}")
    for col in CATEGORIES:
        print(f"   {col:<38} {per_cat[col]:>4}")

    header = (
        "# Generated by eval/build_cuad_questions.py from CUAD expert annotations.\n"
        "# Do not edit by hand — regenerate it. The expected text in each question is\n"
        "# a run of the lawyers' own highlight, checked to survive our PDF parser.\n"
        "# also_accept: the other clauses they highlighted for the same question.\n"
        f"# {survived} questions over {len(pairs)} contracts.\n\n"
    )
    OUT.write_text(header + yaml.safe_dump(
        {"questions": questions}, sort_keys=False, allow_unicode=True, width=100))
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
