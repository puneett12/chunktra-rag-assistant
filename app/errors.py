"""Unexpected errors: a short message for the person, the details in a file.

The details (data/logs/errors.log, which git ignores) can quote document text,
so they are never shown on the page or sent by the API. The person gets a
reference number, which finds the entry in the file.
"""

from __future__ import annotations

import logging
import os
import secrets
import traceback
from datetime import datetime, timezone

from app.config import settings

MAX_LOG = 2_000_000     # bytes; then the file becomes errors.log.1 and a new one starts

log = logging.getLogger(__name__)


def report(exc: BaseException) -> str:
    """Write the details down. Returns what to tell the person."""
    ref = secrets.token_hex(4)
    entry = (f"--- {ref} {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n"
             + "".join(traceback.format_exception(exc)) + "\n")
    path = settings.error_path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG:
            path.replace(path.with_name(path.name + ".1"))
        # owner-only from the moment it exists
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(entry)
    except OSError:     # a full disk must not hide the first problem
        log.error("could not write %s\n%s", path, entry)
    return f"Something went wrong. The details are in {settings.error_file}, reference {ref}."
