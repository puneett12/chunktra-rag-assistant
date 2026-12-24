"""Hybrid retrieval: vector + BM25, fused, then reranked.

This is the part that decides whether the whole system works. Three stages:

  1. recall    -- two cheap searches cast a wide net (CANDIDATES results each)
  2. fusion    -- Reciprocal Rank Fusion merges the two ranked lists
  3. precision -- a cross-encoder reranks the survivors down to TOP_K

Stage 3 is usually the single biggest accuracy win in the project. Phase 2's
eval harness is how you prove that rather than assume it.
"""

from __future__ import annotations

import math
import time
from typing import Any

from app.config import settings
from app.ingestion.chunk import contextualize
from app.retrieval import store
from app.retrieval.embed import embed_query, rerank
from app.retrieval.glossary import expand, load_glossary, terms_for

RRF_K = 60  # standard constant; dampens the influence of any single ranker


def _fuse(vector_hits: list[dict], keyword_hits: list[dict]) -> list[dict]:
    """Reciprocal Rank Fusion: score by position in each list, not raw score.

    Raw scores from a cosine search and BM25 are not on the same scale, so
    averaging them is meaningless. Ranks are comparable; RRF uses those.
    """
    merged: dict[str, dict[str, Any]] = {}
    for rank, hit in enumerate(vector_hits):
        row = merged.setdefault(hit["chunk_id"], dict(hit))
        row["fused_score"] = row.get("fused_score", 0.0) + 1.0 / (RRF_K + rank + 1)
        row["found_by"] = set(row.get("found_by", set())) | {"vector"}
    for rank, hit in enumerate(keyword_hits):
        row = merged.setdefault(hit["chunk_id"], dict(hit))
        row["fused_score"] = row.get("fused_score", 0.0) + 1.0 / (RRF_K + rank + 1)
        row["found_by"] = set(row.get("found_by", set())) | {"keyword"}
    return sorted(merged.values(), key=lambda r: r["fused_score"], reverse=True)


def rank_docs(pool: list[dict], sizes: dict[str, int] | None = None
              ) -> list[tuple[str, float, int]]:
    """Tally the stage-1 vote: (doc_id, total votes, chunks that voted), best first.

    Every chunk in a wide, cheap candidate pool votes for its own document with
    its fused score.

    Summing is the point. A lookalike clause from another contract can be the
    single best match, but it is one chunk. The contract the question names
    matches on many chunks at once -- its title sits in every chunk's header,
    so the company name hits all of them. Many modest votes beat one loud one.

    The catch: a long contract has more chunks to vote with. With `sizes`, each
    document's total is divided by the square root of its chunk count, so a
    3-chunk amendment can beat a 150-chunk contract that merely shares words.
    Square root, not plain division: a long contract that genuinely matches
    still keeps most of its advantage.
    """
    votes: dict[str, float] = {}
    chunks: dict[str, int] = {}
    for row in pool:
        doc = row["meta"].get("doc_id")
        if doc:
            votes[doc] = votes.get(doc, 0.0) + row.get("fused_score", 0.0)
            chunks[doc] = chunks.get(doc, 0) + 1
    if sizes:
        votes = {d: v / math.sqrt(max(sizes.get(d, 1), 1)) for d, v in votes.items()}
    return [(d, votes[d], chunks[d]) for d in sorted(votes, key=votes.get, reverse=True)]


def identify_docs(pool: list[dict], max_docs: int) -> list[str]:
    """Stage 1: which contract(s) is this question about? The top of the vote."""
    return [doc for doc, _, _ in rank_docs(pool)[:max_docs]]


def search(
    query: str,
    top_k: int | None = None,
    candidates: int | None = None,
    use_rerank: bool = True,
    *,
    allowed_tags: list[str],
    doc_ids: list[str] | None = None,
    auto_scope: bool | None = None,
    trace: dict | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search. With `doc_ids`, only those documents compete.

    Restricting to known documents removes the lookalike problem: a question
    about one contract's governing law no longer competes with the governing
    law clauses of every other contract for the candidate slots.

    With `auto_scope` (default: settings.auto_scope) and no `doc_ids`, the
    system works out the documents itself first (see identify_docs).
    `trace`, if given, receives what stage 1 chose and how long each step took
    -- for the eval and debugging. It never changes the results.

    With settings.glossary on, everyday wording gains the contract's own term
    before any search runs (see glossary.py). Only the search sees it.

    `allowed_tags` is required: the caller must say whose search this is.
    Every store call below gets the same tags -- stage 1, vector, scoped
    vector and keyword -- so no path can return, rank or vote with a chunk
    the user may not see. An empty list finds nothing.
    """
    if not allowed_tags:
        return []
    top_k = top_k or settings.top_k
    candidates = candidates or settings.candidates
    auto_scope = settings.auto_scope if auto_scope is None else auto_scope
    trace = {} if trace is None else trace
    clock = time.perf_counter

    def lap(name: str, since: float) -> float:
        now = clock()
        trace[name] = (now - since) * 1000
        return now

    if settings.glossary:
        added = terms_for(query, load_glossary(settings.glossary_path))
        trace["added_terms"] = added
        query = expand(query, added)

    t = clock()
    vector = embed_query(query)
    t = lap("embed_ms", t)

    if doc_ids is None and auto_scope:
        # no reranker here, so a wide pool is nearly free
        # both halves filtered, so a forbidden document can never win the vote
        pool = _fuse(store.vector_search(vector, settings.scope_pool, allowed_tags=allowed_tags),
                     store.bm25_search(query, settings.scope_pool, allowed_tags=allowed_tags))
        sizes = store.doc_sizes() if settings.scope_vote == "norm" else None
        ranking = rank_docs(pool, sizes)
        doc_ids = [doc for doc, _, _ in ranking[:settings.scope_docs]] or None
        trace["scope"] = doc_ids or []
        trace["ranking"] = ranking
        t = lap("stage1_ms", t)

    if doc_ids:
        vector_hits = store.vector_search_in_docs(vector, candidates, doc_ids,
                                                  allowed_tags=allowed_tags)
    else:
        vector_hits = store.vector_search(vector, candidates, allowed_tags=allowed_tags)
    keyword_hits = store.bm25_search(query, candidates, doc_ids, allowed_tags=allowed_tags)

    fused = _fuse(vector_hits, keyword_hits)[:candidates]
    t = lap("retrieve_ms", t)
    if not fused:
        return []

    if use_rerank:
        # the reranker needs the document's identity too, or it scores every
        # contract's termination clause the same and can demote the right one
        passages = [
            contextualize(r["meta"].get("title", ""), r["meta"].get("section", ""), r["text"])
            for r in fused
        ]
        scores = rerank(query, passages)
        for row, s in zip(fused, scores):
            row["rerank_score"] = s
        fused.sort(key=lambda r: r["rerank_score"], reverse=True)
        lap("rerank_ms", t)

    results = fused[:top_k]
    for r in results:
        r["found_by"] = sorted(r.get("found_by", []))
    return results
