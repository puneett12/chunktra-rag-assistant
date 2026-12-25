"""Persistence for the two indexes: Chroma for vectors, BM25 for keywords.

Both live on disk under data/processed/. No server, no account, no cost.
"""

from __future__ import annotations

import os
import pickle
import threading
from typing import Any

from app.config import settings
from app.ingestion.chunk import Chunk, contextualize

COLLECTION = "documents"
BM25_FILE = "bm25.pkl"

# ------------------------------------------------------------- permissions
# A chunk is visible to a user who holds at least one of its access tags.
# Every search function below requires `allowed_tags` (no default): forgetting
# it is an error, and an empty list finds nothing. Fail closed, never open.
#
# Chroma cannot reliably filter on the comma-joined "access_tags" string, so
# each chunk also gets one boolean field per tag ("tag_hr": True). Both vector
# searches filter on those BEFORE the top k is taken.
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


NO_INDEX = "No documents are indexed yet. Run: make ingest"
NO_KEYWORDS = "The keyword index is missing. Run: make ingest"


class IndexMissing(RuntimeError):
    """There is nothing to search. Not the same as finding nothing."""


# Held while the index changes or is read into memory, so nobody keeps a copy
# that was read halfway through a change.
_lock = threading.RLock()
_version = 0


def version() -> int:
    """Goes up when a document is added, so older answers are not reused."""
    return _version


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
    global _vector_cache
    _vector_cache = None
    c = _client()
    try:
        c.delete_collection(COLLECTION)
    except Exception:
        pass


def add_chunks(chunks: list[Chunk], vectors: list[list[float]]) -> None:
    global _vector_cache
    with _lock:
        _add_chunks(chunks, vectors)
        _vector_cache = None    # the copy in memory no longer matches the index


def _add_chunks(chunks: list[Chunk], vectors: list[list[float]]) -> None:
    collection().add(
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


_vector_cache: dict | None = None


def _load_vectors() -> dict:
    """Every chunk's vector in one matrix, read from Chroma once and kept.

    This holds restricted chunks too. Only vector_search may read it, and it
    must apply `by_tag` before ranking anything.
    """
    import numpy as np

    global _vector_cache
    with _lock:
        if _vector_cache is None:
            got = collection().get(include=["embeddings", "documents", "metadatas"])
            metas = got["metadatas"]
            if not metas:       # not kept, so a running app notices the first ingest
                raise IndexMissing(NO_INDEX)
            tags = {key for m in metas for key in m if key.startswith(TAG_PREFIX)}
            _vector_cache = {
                "ids": got["ids"], "texts": got["documents"], "metas": metas,
                "vectors": np.asarray(got["embeddings"], dtype=np.float32),
                # one yes/no column per tag: may a holder of this tag see the chunk?
                "by_tag": {key: np.array([m.get(key) is True for m in metas]) for key in tags},
            }
        return _vector_cache


def _visible_rows(index: dict, allowed_tags: list[str]):
    """Positions in the index of every chunk carrying one of these tags."""
    import numpy as np

    visible = np.zeros(len(index["ids"]), dtype=bool)
    for tag in set(allowed_tags):
        visible |= index["by_tag"].get(f"{TAG_PREFIX}{tag}", False)
    return np.flatnonzero(visible)


def visible_documents(*, allowed_tags: list[str]) -> dict[str, str]:
    """doc_id -> title of every document the user may see, by id."""
    index = _load_vectors()
    metas = [index["metas"][i] for i in _visible_rows(index, allowed_tags)]
    return dict(sorted((m["doc_id"], m["title"]) for m in metas))


def _visible_chunks(doc_id: str, allowed_tags: list[str]) -> list[tuple[str, str, dict]]:
    """(chunk_id, text, meta) of one document's visible chunks, in reading order."""
    index = _load_vectors()
    return sorted(((index["ids"][i], index["texts"][i], index["metas"][i])
                   for i in _visible_rows(index, allowed_tags)
                   if index["metas"][i]["doc_id"] == doc_id), key=lambda c: c[0])


def document_text(doc_id: str, *, allowed_tags: list[str]) -> str:
    """One document put back together, or "" if the user may not see it.

    Each chunk repeats the end of the one before; the repeat is dropped.
    """
    text = ""
    for _, chunk, _ in _visible_chunks(doc_id, allowed_tags):
        limit = min(len(text), len(chunk), settings.chunk_overlap + 60)
        repeat = next((n for n in range(limit, 0, -1) if text.endswith(chunk[:n])), 0)
        text += chunk[repeat:] if repeat else ("\n\n" if text else "") + chunk
    return text


def source_path(doc_id: str, *, allowed_tags: list[str]) -> str:
    """Where a visible document came from. KeyError if the user may not see it."""
    chunks = _visible_chunks(doc_id, allowed_tags)
    if not chunks:
        raise KeyError(doc_id)
    return chunks[0][2]["source_path"]


def vector_search(vector: list[float], k: int, *, allowed_tags: list[str]
                  ) -> list[dict[str, Any]]:
    """The k most similar chunks the user may see, by exact comparison.

    Chroma's own query is approximate: it walks a graph of neighbours, and on
    some process starts it missed a small document whose chunk was the best
    match of all. Comparing against every vector cannot miss, and at this size
    (7,600 chunks, ~11 MB) it takes about a millisecond.

    Forbidden chunks are dropped before ranking, so they can neither be
    returned nor use up the k slots.
    """
    import numpy as np

    if not allowed_tags:
        return []
    index = _load_vectors()
    rows = _visible_rows(index, allowed_tags)
    if not len(rows):
        return []
    # vectors are normalised: dot product = cosine similarity
    sims = index["vectors"][rows] @ np.asarray(vector, dtype=np.float32)
    best = np.argsort(-sims, kind="stable")[:k]    # stable: ties never reorder
    return [{
        "chunk_id": index["ids"][rows[i]],
        "text": index["texts"][rows[i]],
        "meta": index["metas"][rows[i]],
        "vector_score": float(sims[i]),
    } for i in best]


def vector_search_in_docs(vector: list[float], k: int, doc_ids: list[str], *,
                          allowed_tags: list[str]) -> list[dict[str, Any]]:
    """Exact similarity search restricted to the given documents.

    Exact, like vector_search, but reads only these documents' chunks from
    Chroma instead of the copy in memory.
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
    _write_bm25(_bm25_rows(chunks))


def _bm25_rows(chunks: list[Chunk]) -> list[dict]:
    return [{"chunk_id": c.chunk_id, "text": c.text, "meta": {
        "doc_id": c.doc_id, "title": c.title, "page": c.page,
        "section": c.section, "source_path": c.source_path,
        "access_tags": ",".join(c.access_tags),
    }} for c in chunks]


def _write_bm25(rows: list[dict]) -> dict:
    """Index these rows, and replace the file in one step: never half a file."""
    from rank_bm25 import BM25Okapi

    # the same words as Chunk.indexed_text()
    corpus = [contextualize(r["meta"]["title"], r["meta"]["section"], r["text"]).lower().split()
              for r in rows]
    payload = {"index": BM25Okapi(corpus), "meta": rows}
    settings.index_path.mkdir(parents=True, exist_ok=True)
    part = settings.index_path / f"{BM25_FILE}.part"
    with open(part, "wb") as fh:
        pickle.dump(payload, fh)
    os.replace(part, settings.index_path / BM25_FILE)
    return payload


def _read_bm25() -> dict | None:
    path = settings.index_path / BM25_FILE
    if not path.exists():
        return None
    with open(path, "rb") as fh:
        return pickle.load(fh)


def document_ids() -> set[str]:
    """Every document, whoever may see it. Only to keep names from clashing."""
    try:
        return {m["doc_id"] for m in _load_vectors()["metas"]}
    except IndexMissing:
        return set()


def add_document(chunks: list[Chunk], vectors: list[list[float]]) -> None:
    """Add one new document to both indexes of a running app, or to neither."""
    global _bm25_cache, _doc_sizes, _vector_cache, _version
    with _lock:
        # from disk, not memory: make ingest may have run since the app started
        known = _read_bm25()
        if known is None and collection().count():
            raise IndexMissing(NO_KEYWORDS)
        try:
            for i in range(0, len(chunks), 256):
                _add_chunks(chunks[i:i + 256], vectors[i:i + 256])
            _bm25_cache = _write_bm25([*(known or {"meta": []})["meta"], *_bm25_rows(chunks)])
        except BaseException:
            collection().delete(ids=[c.chunk_id for c in chunks])
            raise
        finally:
            _vector_cache = None
            _doc_sizes = None
        _version += 1


_bm25_cache: dict | None = None
_doc_sizes: dict[str, int] | None = None


def _load_bm25() -> dict | None:
    global _bm25_cache
    with _lock:
        if _bm25_cache is None:
            _bm25_cache = _read_bm25()
        return _bm25_cache


def doc_sizes() -> dict[str, int]:
    """How many chunks each document has. Counted once, then cached."""
    global _doc_sizes
    with _lock:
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
    if not allowed_tags:
        return []
    known = _load_bm25()        # one copy throughout: an upload may replace it
    if known is None:
        raise IndexMissing(NO_KEYWORDS)

    scores = known["index"].get_scores(query.lower().split())
    meta = known["meta"]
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
        row = dict(meta[i])
        row["bm25_score"] = float(scores[i])
        out.append(row)
    return out


def all_metadata() -> list[dict]:
    """Every chunk's metadata from BOTH indexes, for the leak check only."""
    bm25 = _load_bm25() or {"meta": []}
    return [*_load_vectors()["metas"], *(row["meta"] for row in bm25["meta"])]


def stats() -> dict[str, Any]:
    try:
        n = collection().count()
    except Exception:
        n = 0
    return {"chunks_indexed": n, "keyword_index": (settings.index_path / BM25_FILE).exists(),
            "index_dir": str(settings.index_path)}
