#!/usr/bin/env python3
"""Build the indexes from everything in data/raw/.

Run:  make ingest      (or: .venv/bin/python scripts/ingest.py)
Safe to re-run -- it rebuilds both indexes from scratch.
"""

from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings                      # noqa: E402
from app.ingestion.access import (                   # noqa: E402
    AccessConfigError, load_rules, labels_for)
from app.ingestion.chunk import chunk_document       # noqa: E402
from app.ingestion.parse import parse                # noqa: E402
from app.retrieval import store                      # noqa: E402
from app.retrieval.embed import embed_passages       # noqa: E402

SUPPORTED = {".pdf", ".html", ".htm", ".docx", ".txt", ".md"}


def main() -> int:
    raw = settings.raw_path
    files = sorted(p for p in raw.rglob("*") if p.suffix.lower() in SUPPORTED)

    if not files:
        print(f"No documents found in {raw}/")
        print("Try:  cp data/samples/*.txt data/raw/")
        return 1

    # Load access rules before any work: a broken rules file must stop ingest,
    # not label everything public.
    try:
        rules = load_rules(settings.access_path)
    except AccessConfigError as e:
        print(f"Cannot ingest: {e}")
        return 1

    print(f"Found {len(files)} document(s) in {raw}/")
    print(f"Access rules: {len(rules)} from {settings.access_path}\n")
    t0 = time.time()

    all_chunks = []
    docs_per_tag: Counter[str] = Counter()
    for i, path in enumerate(files, 1):
        doc = parse(path)
        if doc is None:
            continue
        tags = labels_for(path, rules)
        chunks = chunk_document(doc, access_tags=tags)
        all_chunks.extend(chunks)
        docs_per_tag.update(tags)
        print(f"  [{i}/{len(files)}] {path.name}: {len(chunks)} chunks [{','.join(tags)}]")

    print("\nDocuments per access tag: "
          + ", ".join(f"{t}={n}" for t, n in sorted(docs_per_tag.items())))

    if not all_chunks:
        print("\nNothing to index -- every file failed to parse.")
        return 1

    print(f"\n{len(all_chunks)} chunks total. Embedding...")
    store.reset_collection()

    BATCH = 256
    for i in range(0, len(all_chunks), BATCH):
        batch = all_chunks[i:i + BATCH]
        store.add_chunks(batch, embed_passages([c.indexed_text() for c in batch]))
        print(f"  embedded {min(i + BATCH, len(all_chunks))}/{len(all_chunks)}")

    print("Building keyword (BM25) index...")
    store.build_bm25(all_chunks)

    print(f"\nDone in {time.time() - t0:.1f}s. {store.stats()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
