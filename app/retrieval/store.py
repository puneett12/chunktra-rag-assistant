"""Persistence for the two indexes: Chroma for vectors, BM25 for keywords.

Both live on disk under data/processed/. No server, no account, no cost.
"""

from __future__ import annotations

import pickle
from typing import Any

from app.config import settings
from app.ingestion.chunk import Chunk

COLLECTION = "documents"
BM25_FILE = "bm25.pkl"

# ------------------------------------------------------------- permissions
# A chunk is visible to a user who holds at least one of its access tags.
# Every search function below requires `allowed_tags` (no default): forgetting
# it is an error, and an empty list finds nothing. Fail closed, never open.
#
# Chroma cannot reliably filter on the comma-joined "access_tags" string, so
# each chunk also gets one boolean field per tag ("tag_hr": True) and the
# vector store filters on those INSIDE the query, before the top k is taken.
TAG_PREFIX = "tag_"


def _tag_fields(tags: list[str]) -> dict[str, bool]:
    return {f"{TAG_PREFIX}{t}": True for t in tags}


def _access_where(allowed_tags: list[str]) -> dict:
    """Chroma filter: the chunk carries at least one of `allowed_tags`."""
    conds = [{f"{TAG_PREFIX}{t}": True} for t in sorted(set(allowed_tags))]
    return conds[0] if len(conds) == 1 else {"$or": conds}


def _visible(access_tags: str, allowed: set[str]) -> bool:
    """Same rule for the BM25 side, which keeps the comma-joined string."""
    return bool(set(access_tags.split(",")) & allowed)


# --------------------------------------------------------------- vector store
def _client():
    import chromadb

    settings.index_path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(settings.index_path / "chroma"))


def collection():
    return _client().get_or_create_collection(
        name=COLLECTION, metadata={"hnsw:space": "cosine"}
    )


def reset_collection() -> None:
    c = _client()
    try:
        c.delete_collection(COLLECTION)
    except Exception:
        pass


def add_chunks(chunks: list[Chunk], vectors: list[list[float]]) -> None:
    col = collection()
    col.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=vectors,
        documents=[c.text for c in chunks],
        metadatas=[{
            "doc_id": c.doc_id,
            "title": c.title,
            "page": c.page,
            "section": c.section,
            "source_path": c.source_path,
            "access_tags": ",".join(c.access_tags),
            **_tag_fields(c.access_tags),
        } for c in chunks],
    )


def vector_search(vector: list[float], k: int, *, allowed_tags: list[str]
                  ) -> list[dict[str, Any]]:
    """The k most similar chunks the user may see.

    The permission filter runs inside the query, so the k results are taken
    from allowed chunks only -- filtering afterwards would let restricted
    chunks use up the k slots and starve the results.
    """
    if not allowed_tags:
        return []
    col = collection()
    res = col.query(query_embeddings=[vector], n_results=k,
                    where=_access_where(allowed_tags))
    out = []
    for i in range(len(res["ids"][0])):
        meta = res["metadatas"][0][i]
        out.append({
            "chunk_id": res["ids"][0][i],
            "text": res["documents"][0][i],
            "meta": meta,
            # chroma returns cosine distance; convert to a similarity
            "vector_score": 1.0 - float(res["distances"][0][i]),
        })
    return out


def vector_search_in_docs(vector: list[float], k: int, doc_ids: list[str], *,
                          allowed_tags: list[str]) -> list[dict[str, Any]]:
    """Exact similarity search restricted to the given documents.

    Brute force on purpose. A contract has at most a few hundred chunks, so
    comparing against every one is instant and exact — and it avoids the
    approximate index, which can fail outright when a filter leaves it fewer
    matches than requested.
    """
    import numpy as np

    if not allowed_tags or not doc_ids:
        return []
    in_docs = ({"doc_id": doc_ids[0]} if len(doc_ids) == 1
               else {"doc_id": {"$in": list(doc_ids)}})
    # scoping must never bypass permissions: both conditions, in the query
    where = {"$and": [in_docs, _access_where(allowed_tags)]}
    got = collection().get(where=where, include=["embeddings", "documents", "metadatas"])
    if not got["ids"]:
        return []
    emb = np.asarray(got["embeddings"], dtype=np.float32)
    sims = emb @ np.asarray(vector, dtype=np.float32)   # vectors are normalised: dot = cosine
    out = []
    for i in np.argsort(-sims):
        meta = got["metadatas"][i]
        out.append({
            "chunk_id": got["ids"][i],
            "text": got["documents"][i],
            "meta": meta,
            "vector_score": float(sims[i]),
        })
        if len(out) == k:
            break
    return out


# ----------------------------------------------------------------- bm25 index
def build_bm25(chunks: list[Chunk]) -> None:
    from rank_bm25 import BM25Okapi

    corpus = [c.indexed_text().lower().split() for c in chunks]
    index = BM25Okapi(corpus)
    payload = {
        "index": index,
        "meta": [{"chunk_id": c.chunk_id, "text": c.text, "meta": {
            "doc_id": c.doc_id, "title": c.title, "page": c.page,
            "section": c.section, "source_path": c.source_path,
            "access_tags": ",".join(c.access_tags),
        }} for c in chunks],
    }
    settings.index_path.mkdir(parents=True, exist_ok=True)
    with open(settings.index_path / BM25_FILE, "wb") as fh:
        pickle.dump(payload, fh)


_bm25_cache: dict | None = None
_doc_sizes: dict[str, int] | None = None


def _load_bm25() -> dict | None:
    global _bm25_cache
    path = settings.index_path / BM25_FILE
    if _bm25_cache is None and path.exists():
        with open(path, "rb") as fh:
            _bm25_cache = pickle.load(fh)
    return _bm25_cache


def doc_sizes() -> dict[str, int]:
    """How many chunks each document has. Counted once, then cached."""
    global _doc_sizes
    if _doc_sizes is None:
        cache = _load_bm25() or {"meta": []}
        _doc_sizes = {}
        for row in cache["meta"]:
            d = row["meta"]["doc_id"]
            _doc_sizes[d] = _doc_sizes.get(d, 0) + 1
    return _doc_sizes


def bm25_search(query: str, k: int, doc_ids: list[str] | None = None, *,
                allowed_tags: list[str]) -> list[dict[str, Any]]:
    """The k best keyword matches the user may see.

    Forbidden chunks are dropped BEFORE ranking, like `doc_ids`, so they can
    neither be returned nor take a slot. (Word rarity is still learned from
    the whole corpus, restricted chunks included: it shifts scores slightly
    but can never return restricted text.)
    """
    if not allowed_tags or _load_bm25() is None:
        return []

    scores = _bm25_cache["index"].get_scores(query.lower().split())
    meta = _bm25_cache["meta"]
    allowed = set(allowed_tags)
    pool = [i for i in range(len(scores))
            if _visible(str(meta[i]["meta"].get("access_tags", "")), allowed)]
    if doc_ids:
        wanted = set(doc_ids)
        pool = [i for i in pool if meta[i]["meta"]["doc_id"] in wanted]
    ranked = sorted(pool, key=lambda i: scores[i], reverse=True)[:k]
    out = []
    for i in ranked:
        if scores[i] <= 0:
            continue
        row = dict(_bm25_cache["meta"][i])
        row["bm25_score"] = float(scores[i])
        out.append(row)
    return out


def stats() -> dict[str, Any]:
    try:
        n = collection().count()
    except Exception:
        n = 0
    return {"chunks_indexed": n, "index_dir": str(settings.index_path)}
