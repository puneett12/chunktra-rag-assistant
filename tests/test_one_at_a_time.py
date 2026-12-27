"""The Mac's graphics chip stops the whole program if two threads use it at once."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from app.retrieval import embed


def test_the_models_are_never_used_by_two_people_at_once(monkeypatch):
    using, most = 0, 0
    count = threading.Lock()

    def use(size):
        nonlocal using, most
        with count:
            using += 1
            most = max(most, using)
        time.sleep(0.01)
        with count:
            using -= 1
        return np.zeros(size)

    class Model:
        def encode(self, texts, **_):
            return use((len(texts), 3)) if isinstance(texts, list) else use(3)

        def predict(self, pairs):
            return use(len(pairs))

    monkeypatch.setattr(embed, "embedder", Model)
    monkeypatch.setattr(embed, "reranker", Model)
    jobs = [lambda: embed.embed_query("q"), lambda: embed.rerank("q", ["a", "b"]),
            lambda: embed.embed_passages(["a"])] * 5
    with ThreadPoolExecutor(len(jobs)) as pool:
        done = [f.result() for f in [pool.submit(j) for j in jobs]]
    assert most == 1
    assert done[:3] == [[0, 0, 0], [0, 0], [[0, 0, 0]]]
