"""How much one person may ask for in 24 hours, so nobody can use up the computer.

Kept in memory: a restart starts the count again, and only the owner can do that.
0 means no limit, which is the default.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

DAY = 24 * 3600

_used: dict[tuple[str, str], list[float]] = {}
_lock = threading.Lock()


class LimitReached(RuntimeError):
    pass


@contextmanager
def counted(user_id: str, what: str, most: int):
    """Count one `what` ("question", "review"). Not counted if it could not be done.

    Counted before the work starts, so asking many at once does not get around it.
    """
    if not most:
        yield
        return
    now = time.monotonic()
    key = (user_id, what)
    with _lock:
        for k in [k for k, times in _used.items() if now - times[-1] >= DAY]:
            del _used[k]
        recent = [t for t in _used.get(key, []) if now - t < DAY]
        if len(recent) >= most:
            hours = max(1, round((DAY - (now - recent[0])) / 3600))
            raise LimitReached(f"You have used your {most} {what}s for today. "
                               f"Try again in about {hours} hour{'s' if hours > 1 else ''}.")
        _used[key] = [*recent, now]
    try:
        yield
    except BaseException:
        with _lock:
            times = _used.get(key, [])
            if now in times:
                times.remove(now)
            if not times:
                _used.pop(key, None)
        raise
