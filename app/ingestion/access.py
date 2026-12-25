"""Decide who may see a document, at ingest time.

The rules live in data/access.yaml, not in code, so whoever owns the documents
can change access without touching Python. Two properties matter:

- First match wins. Rules are checked top to bottom; the order is the policy.
- Fail closed. A file no rule matches gets the tag "unlabelled", which no role
  is ever granted. A forgotten rule hides a document; it never leaks one.

A missing or malformed rules file stops ingest with an error rather than
quietly labelling everything public.

Labelling is only half of permissions: enforcing the tags in every search
path is Phase 4.2.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

import yaml

from app.config import settings

UNLABELLED = "unlabelled"

# Files added on the website are kept in <raw>/uploads/<tag>/. The folder IS the
# label, so the choice cannot be lost, and a rule such as "*.pdf" cannot undo it.
UPLOADS = "uploads"

# What the evaluation searches with. The API and interface use the tags of
# whoever is asking instead (app/users.py).
PUBLIC_TAGS = ["public"]


class AccessConfigError(ValueError):
    """The access rules file is missing or does not have the expected shape."""


@dataclass(frozen=True)
class Rule:
    match: str               # shell-style pattern, lower-cased
    tags: tuple[str, ...]    # lower-cased, never empty


def load_rules(path: Path) -> list[Rule]:
    """Read and validate the rules file. Raises AccessConfigError on any problem."""
    if not path.exists():
        raise AccessConfigError(f"Access rules file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise AccessConfigError(f"{path}: not valid YAML ({e})") from e

    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise AccessConfigError(f"{path}: expected a top-level 'rules:' list")

    rules: list[Rule] = []
    for i, raw in enumerate(data["rules"], 1):
        where = f"{path}: rule {i}"
        if not isinstance(raw, dict):
            raise AccessConfigError(f"{where}: expected 'match' and 'tags'")
        match, tags = raw.get("match"), raw.get("tags")
        if not isinstance(match, str) or not match.strip():
            raise AccessConfigError(f"{where}: 'match' must be a non-empty string")
        if (not isinstance(tags, list) or not tags
                or not all(isinstance(t, str) and t.strip() for t in tags)):
            raise AccessConfigError(f"{where}: 'tags' must be a non-empty list of names")
        cleaned = tuple(t.strip().lower() for t in tags)
        # The vector store saves tags as one comma-joined string.
        if any("," in t for t in cleaned):
            raise AccessConfigError(f"{where}: a tag cannot contain a comma")
        rules.append(Rule(match=match.strip().lower(), tags=cleaned))
    return rules


def labels_for(filename: str | Path, rules: list[Rule]) -> list[str]:
    """Tags for one file: the first matching rule's, else ["unlabelled"].

    An uploaded file has the tag its folder names, whatever the rules say.
    """
    path = Path(filename)
    place = (settings.raw_path.name, UPLOADS)
    if path.parts[-4:-2] == place:
        return [path.parts[-2].lower()]
    if place in zip(path.parts, path.parts[1:]):
        return [UNLABELLED]     # in the uploads folder, but not under a tag
    name = path.name.lower()
    for rule in rules:
        if fnmatchcase(name, rule.match):
            return list(rule.tags)
    return [UNLABELLED]
