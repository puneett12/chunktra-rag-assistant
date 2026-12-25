"""The audit log: who asked what, when, and which documents they were shown.

One JSON object per line in data/audit/audit.jsonl, which git ignores.

It records document names, never passages or answers: otherwise the log would
become a second copy of the restricted text, without the access rules. The
questions themselves can still be sensitive, so protect the file.

Callers write the entry BEFORE returning a result. If it cannot be written the
error is raised, so nobody is shown documents without a record of it.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.config import settings

_lock = threading.Lock()


def record(user_id: str, action: str, question: str, source_paths: list[str],
           answered: bool | None = None) -> None:
    """Append one entry. `answered` is None when no answer was attempted."""
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "user": user_id,
        "action": action,
        "question": question,
        "documents": sorted({Path(p).name for p in source_paths}),
        "answered": answered,
    }
    # json escapes line breaks, so a question cannot forge a second entry
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    path = settings.audit_path
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        # owner-only from the moment it exists
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line)


def record_answer(user_id: str, question: str, result: dict) -> None:
    """Log one answer_question() result."""
    record(user_id, "ask", question,
           [s["source_path"] for s in result.get("sources", [])],
           answered=bool(result.get("grounded")))


def usage(user_id: str, days: int = 30, today: date | None = None) -> list[dict]:
    """This user's questions and reviews for each day, oldest first, today last.

    Counted from the log, so days before the log began, or lines somebody
    removed, count as nothing. Days are in this computer's time zone.
    """
    today = today or date.today()
    counts = {today - timedelta(days=n): {"questions": 0, "reviews": 0}
              for n in reversed(range(days))}
    kinds = {"ask": "questions", "review start": "reviews"}
    try:
        with settings.audit_path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                    if e["user"] != user_id or e["action"] not in kinds:
                        continue
                    day = datetime.fromisoformat(e["time"]).astimezone().date()
                except (ValueError, KeyError, TypeError):
                    continue        # a damaged line must not hide the rest
                if day in counts:
                    counts[day][kinds[e["action"]]] += 1
    except FileNotFoundError:
        pass
    return [{"day": day.isoformat(), **c} for day, c in counts.items()]
