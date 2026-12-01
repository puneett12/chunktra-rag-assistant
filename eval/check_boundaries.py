#!/usr/bin/env python3
"""How many expected answers are split across a chunk boundary?

If an answer straddles two chunks, no single retrieved passage contains it, so
the scorer can never count it as found — however good retrieval gets. This
measures that ceiling directly, without loading any models: it re-chunks each
contract with the current settings and checks every expected answer against
the chunks of its own document.

Run it after any chunking change. It takes seconds, not the ten minutes a full
retrieval eval does.

Usage:
  .venv/bin/python eval/check_boundaries.py
  CHUNK_SIZE=1500 .venv/bin/python eval/check_boundaries.py     # try a setting
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from app.config import settings  # noqa: E402
from app.ingestion.chunk import chunk_document  # noqa: E402
from app.ingestion.parse import parse  # noqa: E402
from run_eval import _norm  # noqa: E402

DEFAULT = Path(__file__).parent / "questions_cuad.yaml"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(DEFAULT))
    ap.add_argument("--show", type=int, default=3, help="how many split examples to print")
    args = ap.parse_args()

    spec = yaml.safe_load(Path(args.questions).read_text())
    items = [q for q in spec.get("questions", []) if not q.get("unanswerable")]

    by_doc: dict[str, list[dict]] = defaultdict(list)
    for q in items:
        by_doc[q["expect_doc"]].append(q)

    files = {p.stem: p for p in settings.raw_path.iterdir() if p.is_file()}
    split: list[dict] = []
    absent = 0
    chunk_counts: list[int] = []

    for doc_id, qs in by_doc.items():
        path = files.get(doc_id)
        doc = parse(path) if path else None
        if doc is None:
            absent += len(qs)
            continue
        chunks = [_norm(c.text) for c in chunk_document(doc)]
        chunk_counts.append(len(chunks))
        for q in qs:
            if not any(_norm(q["expect_text"]) in c for c in chunks):
                split.append(q)

    checked = len(items) - absent
    whole = checked - len(split)
    print(f"Question set: {Path(args.questions).name}")
    print(f"chunk_size={settings.chunk_size}  overlap={settings.chunk_overlap}  "
          f"avg chunks/contract={sum(chunk_counts) / max(len(chunk_counts), 1):.0f}\n")
    print(f"answers checked:            {checked}")
    if absent:
        print(f"  document not on disk:     {absent}")
    print(f"  inside a single chunk:    {whole}")
    print(f"  split across chunks:      {len(split)}  ({len(split) / max(checked, 1):.1%})")
    print(f"\n  ceiling on Recall@k:      {whole / max(checked, 1):.1%}"
          f"   <- the best any retriever could score with this chunking")

    cats = Counter(q.get("category", "-") for q in items)
    split_cats = Counter(q.get("category", "-") for q in split)
    if len(cats) > 1:
        print(f"\n  {'By category:':<40} {'split':>7}")
        for cat in sorted(cats):
            print(f"   {cat:<38} {split_cats[cat]:>3}/{cats[cat]:<4}")

    for q in split[: args.show]:
        print(f"\n  e.g. {q['expect_doc'][:70]}")
        print(f"       [{q.get('category', '')}] \"{q['expect_text']}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
