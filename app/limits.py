"""How much may be asked for in 24 hours, so nobody can use up the computer.

Each person has a limit, and so has the whole site: where anyone can sign up, one
person can have many accounts.

Kept in memory: a restart starts the count again, and only the owner can do that.
0 means no limit, which is the default.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

DAY = 24 * 3600
SITE = "(everybody)"        # not an account id: those start with acct-

_used: dict[tuple[str, str], list[float]] = {}
_lock = threading.Lock()


class LimitReached(RuntimeError):
    pass


def _wait(oldest: float, now: float) -> str:
    hours = max(1, round((DAY - (now - oldest)) / 3600))
    return f"Try again in about {hours} hour{'s' if hours > 1 else ''}."


@contextmanager
def counted(user_id: str, what: str, most: int, site: int = 0):
    """Count one `what` ("question", "review"). Not counted if it could not be done.

    `most` is for this person and `site` for everybody together. Counted before the
    work starts, so asking many at once does not get around it.
    """
    now = time.monotonic()
    checks = [(key, limit) for key, limit in (((user_id, what), most), ((SITE, what), site)) if limit]
    with _lock:
        for k in [k for k, times in _used.items() if now - times[-1] >= DAY]:
            del _used[k]
        for key, limit in checks:       # all of them first, so a refusal counts nowhere
            recent = [t for t in _used.get(key, []) if now - t < DAY]
            if len(recent) >= limit:
                who = "This site has reached its" if key[0] == SITE else "You have used your"
                raise LimitReached(f"{who} {limit} {what}s for today. {_wait(recent[0], now)}")
        for key, _ in checks:
            _used[key] = [t for t in _used.get(key, []) if now - t < DAY] + [now]
    try:
        yield
    except BaseException:
        with _lock:
            for key, _ in checks:
                times = _used.get(key, [])
                if now in times:
                    times.remove(now)
                if not times:
                    _used.pop(key, None)
        raise
