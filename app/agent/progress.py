"""Saves a review's progress to disk, so it can be approved another day.

LangGraph's own in-memory store, plus one file per review. The files hold
quotes from documents, so they are readable by this account only, and
app/agent/review.py checks the user before opening one.
"""

from __future__ import annotations

import fcntl
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import ormsgpack
from langgraph.checkpoint.memory import InMemorySaver


class Turn:
    """A lock that also works between programs: the API, the page, the terminal.

    The system releases it if the program holding it stops, so a crash never
    leaves it stuck. While held, the file names the review that is running.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def take(self, wait: bool = False) -> int | None:
        """A handle to give back later, or None if somebody else has it."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        for attempt in range(6):    # holder() below may touch it for an instant
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
                return fd
            except BlockingIOError:
                time.sleep(0.05)
        os.close(fd)
        return None

    @staticmethod
    def name(fd: int, review_id: str) -> None:
        os.ftruncate(fd, 0)
        os.pwrite(fd, review_id.encode(), 0)

    @staticmethod
    def give_back(fd: int) -> None:
        os.ftruncate(fd, 0)
        os.close(fd)

    def holder(self) -> str | None:
        """The review that is running now, if any."""
        try:
            fd = os.open(self.path, os.O_RDONLY)
        except FileNotFoundError:
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return None         # we got it, so nobody was holding it
        except BlockingIOError:
            return os.pread(fd, 64, 0).decode() or None
        finally:
            os.close(fd)

    @contextmanager
    def waiting(self):
        fd = self.take(wait=True)
        try:
            yield
        finally:
            self.give_back(fd)


class FileSaver(InMemorySaver):
    def __init__(self, folder: Path):
        super().__init__()
        self.folder = Path(folder)
        self._lock = threading.Lock()    # LangGraph saves from several threads

    def _path(self, review_id: str) -> Path:
        # the id becomes a file name: nothing but the shape we create ourselves
        if not re.fullmatch(r"[0-9a-f]{12}", review_id):
            raise ValueError("not a review id")
        return self.folder / f"{review_id}.review"

    def load(self, review_id: str) -> bool:
        """Read one review back into memory. False if there is no such review."""
        try:
            path = self._path(review_id)
        except ValueError:
            return False
        if not path.exists():
            return False
        data = ormsgpack.unpackb(path.read_bytes())
        for ns, checkpoint_id, *saved in data["checkpoints"]:
            self.storage[review_id][ns][checkpoint_id] = (
                tuple(saved[0]), tuple(saved[1]), saved[2])
        for ns, checkpoint_id, task, idx, channel, value, task_path in data["writes"]:
            self.writes[(review_id, ns, checkpoint_id)][(task, idx)] = (
                task, channel, tuple(value), task_path)
        for ns, channel, version, value in data["blobs"]:
            self.blobs[(review_id, ns, channel, version)] = tuple(value)
        return True

    def _save(self, review_id: str) -> None:
        path = self._path(review_id)
        data = {
            "checkpoints": [[ns, cid, *saved] for ns, by_id in self.storage[review_id].items()
                            for cid, saved in by_id.items()],
            "writes": [[k[1], k[2], task, idx, w[1], w[2], w[3]]
                       for k, by_task in self.writes.items() if k[0] == review_id
                       for (task, idx), w in by_task.items()],
            "blobs": [[k[1], k[2], k[3], v] for k, v in self.blobs.items() if k[0] == review_id],
        }
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        # write a full copy, then swap it in: a crash cannot leave half a file
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(ormsgpack.packb(data))
        os.replace(tmp, path)

    def put(self, config, checkpoint, metadata, new_versions):
        with self._lock:
            out = super().put(config, checkpoint, metadata, new_versions)
            self._save(config["configurable"]["thread_id"])
        return out

    def put_writes(self, config, writes, task_id, task_path=""):
        with self._lock:
            super().put_writes(config, writes, task_id, task_path)
            self._save(config["configurable"]["thread_id"])
