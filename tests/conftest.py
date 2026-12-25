import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def audit_file(monkeypatch, tmp_path):
    """No test may write to the real audit log."""
    path = tmp_path / "audit" / "audit.jsonl"
    monkeypatch.setattr(settings, "audit_file", str(path))
    return path


@pytest.fixture(autouse=True)
def error_file(monkeypatch, tmp_path):
    """Nor to the real error log."""
    path = tmp_path / "logs" / "errors.log"
    monkeypatch.setattr(settings, "error_file", str(path))
    return path


@pytest.fixture(autouse=True)
def accounts_file(monkeypatch, tmp_path):
    """Nor to the real accounts, nor depend on whether .env turns login on."""
    path = tmp_path / "accounts" / "accounts.db"
    monkeypatch.setattr(settings, "accounts_file", str(path))
    monkeypatch.setattr(settings, "require_login", False)
    monkeypatch.setattr(settings, "invite_only", False)
    monkeypatch.setattr(settings, "questions_per_day", 0)
    monkeypatch.setattr(settings, "reviews_per_day", 0)
    return path


@pytest.fixture(autouse=True)
def no_old_answers():
    """No test may be answered from another test's memory."""
    from app.generation import cache

    cache.clear()
