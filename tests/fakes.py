"""Small in-memory stand-ins shared by the retrieval and permission tests.

FakeCollection behaves like a chroma collection for the calls the store
makes (add, get, query) and evaluates `where` filters for real, so tests
check the filters the store builds -- not a stub that accepts anything.
It searches exactly; Chroma's approximate index is checked on the real
index instead.
"""

import numpy as np


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return (v / np.linalg.norm(v)).tolist()


def matches(meta, where):
    """Evaluate a chroma `where` filter ($and, $or, $in, equality) on one row.

    As strict as real Chroma: $and / $or need at least two conditions, or
    Chroma raises ValueError -- so a filter that would crash there fails here.
    """
    for op in ("$and", "$or"):
        if op in where and len(where[op]) < 2:
            raise ValueError(f"{op} needs at least two where expressions (as in Chroma)")
    if "$and" in where:
        return all(matches(meta, w) for w in where["$and"])
    if "$or" in where:
        return any(matches(meta, w) for w in where["$or"])
    (key, cond), = where.items()
    if isinstance(cond, dict):
        return meta.get(key) in cond["$in"]
    return meta.get(key) == cond


class FakeCollection:
    """Mimics chroma's collection.add(...), .get(...) and .query(...)."""

    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.last_where = None

    def add(self, ids, embeddings, documents, metadatas):
        for i, e, d, m in zip(ids, embeddings, documents, metadatas):
            self.rows.append({"id": i, "emb": e, "text": d, "meta": m})

    def _filter(self, where):
        self.last_where = where
        return [r for r in self.rows if where is None or matches(r["meta"], where)]

    def get(self, where=None, include=None):
        hits = self._filter(where)
        return {
            "ids": [r["id"] for r in hits],
            "documents": [r["text"] for r in hits],
            "metadatas": [r["meta"] for r in hits],
            "embeddings": [r["emb"] for r in hits],
        }

    def query(self, query_embeddings, n_results, where=None):
        q = np.asarray(query_embeddings[0], dtype=np.float32)
        hits = sorted(self._filter(where),
                      key=lambda r: -float(np.dot(r["emb"], q)))[:n_results]
        one = lambda f: [[f(r) for r in hits]]  # noqa: E731
        return {"ids": one(lambda r: r["id"]), "documents": one(lambda r: r["text"]),
                "metadatas": one(lambda r: r["meta"]),
                "distances": one(lambda r: 1.0 - float(np.dot(r["emb"], q)))}
