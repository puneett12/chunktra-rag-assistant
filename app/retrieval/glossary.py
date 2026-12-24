"""Add contract terms to questions asked in everyday words.

People ask whether liability is "capped"; contracts say "limitation of
liability". The reranker does not bridge that gap well: on 53 CUAD questions
the contract's own wording found 10 more clauses and lost none.

The entries live in data/glossary.yaml, not in code. Terms are only ever added,
never swapped, because the rest of the question matters too -- above all the
name of the contract.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml


class GlossaryError(ValueError):
    """The glossary file is missing or does not have the expected shape."""


@dataclass(frozen=True)
class Entry:
    phrases: tuple[str, ...]     # any one of these triggers the entry
    adds: tuple[str, ...]        # contract terms to add
    requires: tuple[str, ...] = ()   # if set, one of these must be present too


def _names(raw: dict, key: str, where: str) -> tuple[str, ...]:
    value = raw.get(key)
    if (not isinstance(value, list) or not value
            or not all(isinstance(v, str) and v.strip() for v in value)):
        raise GlossaryError(f"{where}: '{key}' must be a non-empty list of phrases")
    return tuple(" ".join(v.lower().split()) for v in value)


@lru_cache(maxsize=4)
def load_glossary(path: Path) -> tuple[Entry, ...]:
    """Read and validate the glossary. Raises GlossaryError on any problem."""
    if not path.exists():
        raise GlossaryError(f"Glossary file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise GlossaryError(f"{path}: not valid YAML ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise GlossaryError(f"{path}: expected a top-level 'entries:' list")

    entries = []
    for i, raw in enumerate(data["entries"], 1):
        where = f"{path}: entry {i}"
        if not isinstance(raw, dict):
            raise GlossaryError(f"{where}: expected 'phrases' and 'adds'")
        # a misspelt 'requires' would silently make the entry fire too often
        if unknown := set(raw) - {"phrases", "requires", "adds"}:
            raise GlossaryError(f"{where}: unknown key {sorted(map(str, unknown))}")
        entries.append(Entry(
            phrases=_names(raw, "phrases", where),
            adds=_names(raw, "adds", where),
            requires=_names(raw, "requires", where) if "requires" in raw else ()))
    return tuple(entries)


def _has(text: str, phrase: str) -> bool:
    """Is `phrase` in `text` as whole words? Both already lower-cased."""
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def terms_for(question: str, entries: tuple[Entry, ...]) -> list[str]:
    """Contract terms this question should gain, in file order, no repeats."""
    text = " ".join(question.lower().split())
    found: list[str] = []
    for e in entries:
        if not any(_has(text, p) for p in e.phrases):
            continue
        if e.requires and not any(_has(text, r) for r in e.requires):
            continue
        found += [t for t in e.adds if t not in found and not _has(text, t)]
    return found


def expand(question: str, terms: list[str]) -> str:
    return f"{question} ({', '.join(terms)})" if terms else question
