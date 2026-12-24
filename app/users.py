"""Demo users: who is asking, and which access tags they hold.

The users live in data/users.yaml. Whoever is chosen, only their tags reach
search(), which enforces them on every path. Nothing here checks identity:
this stands in for a real login.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from app.ingestion.access import UNLABELLED

GUEST = "guest"


class UsersConfigError(ValueError):
    """The users file is missing or does not have the expected shape."""


class UnknownUser(LookupError):
    """Someone claimed to be a user who is not in the file."""


@dataclass(frozen=True)
class User:
    id: str
    name: str
    tags: tuple[str, ...]


def load_users(path: Path) -> dict[str, User]:
    """Read and validate the users file. Raises UsersConfigError on any problem."""
    if not path.exists():
        raise UsersConfigError(f"Users file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise UsersConfigError(f"{path}: not valid YAML ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("users"), list):
        raise UsersConfigError(f"{path}: expected a top-level 'users:' list")

    users: dict[str, User] = {}
    for i, raw in enumerate(data["users"], 1):
        where = f"{path}: user {i}"
        if not isinstance(raw, dict):
            raise UsersConfigError(f"{where}: expected 'id', 'name' and 'sees'")
        for key in ("id", "name"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise UsersConfigError(f"{where}: '{key}' must be a non-empty string")
        sees = raw.get("sees")
        if (not isinstance(sees, list) or not sees
                or not all(isinstance(t, str) and t.strip() for t in sees)):
            raise UsersConfigError(f"{where}: 'sees' must be a non-empty list of tags")
        uid = raw["id"].strip().lower()
        tags = tuple(t.strip().lower() for t in sees)
        if uid in users:
            raise UsersConfigError(f"{where}: '{uid}' is listed twice")
        if UNLABELLED in tags:
            raise UsersConfigError(f"{where}: '{UNLABELLED}' cannot be granted")
        users[uid] = User(uid, raw["name"].strip(), tags)
    if GUEST not in users:
        raise UsersConfigError(f"{path}: a '{GUEST}' user is required")
    return users


def find_user(users: dict[str, User], user_id: str | None) -> User:
    """The named user, or the guest if nobody is named.

    An unknown name is an error, not a guest: a typo should be noticed.
    """
    if user_id is None:
        return users[GUEST]
    try:
        return users[user_id.strip().lower()]
    except KeyError:
        raise UnknownUser(user_id) from None
