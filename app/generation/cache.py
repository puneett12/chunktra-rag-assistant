"""Finished answers, kept in memory so that a repeated question is instant.

An answer is stored under the question AND everything that shaped it: who may
see what, the options, and every setting. So a user can only get back an answer
made from documents they may see.

Nothing is written to disk. A restart, which is also what loads a new index,
empties it.
"""

from __future__ import annotations

import copy
import threading
from collections import OrderedDict

from app.config import settings

_answers: OrderedDict[tuple, dict] = OrderedDict()
_lock = threading.Lock()        # the API answers several people at once


def key(question: str, *, allowed_tags: list[str], **options) -> tuple:
    """Capitals and spacing do not matter; different words are a new question."""
    return (" ".join(question.lower().split()), frozenset(allowed_tags),
            tuple(sorted(options.items())), settings.model_dump_json())


def get(k: tuple) -> dict | None:
    with _lock:
        if k not in _answers:
            return None
        _answers.move_to_end(k)
        # a copy: whoever gets it may change it
        return copy.deepcopy(_answers[k])


def put(k: tuple, result: dict) -> None:
    with _lock:
        _answers[k] = copy.deepcopy(result)
        _answers.move_to_end(k)
        while len(_answers) > settings.answer_cache:
            _answers.popitem(last=False)        # the one unused for longest


def clear() -> None:
    with _lock:
        _answers.clear()
