"""Add one document to a running app, visible only to the people chosen for it.

The choice is kept as the folder the file is saved in (see access.UPLOADS), so
make ingest gives it the same label. The slow and doubtful parts, reading and
embedding, come first: until they succeed nothing is saved.
"""

from __future__ import annotations

import re
import tempfile
import threading
import unicodedata
from pathlib import Path

from app import audit
from app.config import settings
from app.ingestion.access import UPLOADS
from app.ingestion.chunk import chunk_document
from app.ingestion.parse import SUPPORTED, parse
from app.retrieval import store
from app.retrieval.embed import embed_passages
from app.users import User

MAX_BYTES = 25 * 1024 * 1024
MAX_PASSAGES = 5000         # about 1,300 full pages
MAX_NAME = 150

_one_at_a_time = threading.Lock()


class UploadError(ValueError):
    """This file cannot be added; the message says why."""


class Clash(UploadError):
    """Not now, or not under this name."""


class TooLarge(UploadError):
    def __init__(self) -> None:
        super().__init__(f"The file is larger than {MAX_BYTES // 1024 ** 2} MB.")


def _safe_name(name: str) -> str:
    """The file's own name, with nothing in it that could lead to another folder."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w .,()&+-]", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    path = Path(name)
    if path.suffix.lower() not in SUPPORTED:
        raise UploadError("Use a PDF, Word (.docx), HTML, .txt or .md file.")
    if not re.search(r"\w", path.stem) or len(name.encode()) > MAX_NAME:
        raise UploadError("Give the file a shorter, simpler name first.")
    return name


def _key(doc_id: str) -> str:
    return unicodedata.normalize("NFC", doc_id).casefold()


def _taken(stem: str) -> bool:
    """A document is known by its file name without the ending, so that must be new."""
    names = store.document_ids() | {p.stem for p in settings.raw_path.rglob("*")
                                    if p.suffix.lower() in SUPPORTED}
    return _key(stem) in {_key(n) for n in names}


def add(user: User, name: str, data: bytes, access: str) -> dict:
    """Read, index and save one file. Only for tags the user holds."""
    if access not in user.tags or not re.fullmatch(r"[a-z0-9_-]+", access):
        raise UploadError("Choose who can see this document.")
    if len(data) > MAX_BYTES:
        raise TooLarge()
    name = _safe_name(name)
    if not _one_at_a_time.acquire(blocking=False):
        raise Clash("Another document is being added. Try again in a minute.")
    try:
        return _add(user, name, data, access)
    finally:
        _one_at_a_time.release()


def _add(user: User, name: str, data: bytes, access: str) -> dict:
    if _taken(Path(name).stem):
        raise Clash("There is already a document with this name. Rename the file first.")
    final = settings.raw_path / UPLOADS / access / name
    with tempfile.TemporaryDirectory() as folder:
        draft = Path(folder) / name
        draft.write_bytes(data)
        doc = parse(draft)
    if doc is None:
        raise UploadError("No text could be read from this file. Scanned pages do not work yet.")
    doc.source_path = str(final)
    chunks = chunk_document(doc, access_tags=[access])
    if not chunks:
        raise UploadError("No text could be read from this file. Scanned pages do not work yet.")
    if len(chunks) > MAX_PASSAGES:
        raise UploadError("This document is too long. Split it into parts first.")
    vectors = embed_passages([c.indexed_text() for c in chunks])

    # written down first: no new document without a record of who added it
    audit.record(user.id, "upload", f"visible to: {access}", [name])
    final.parent.mkdir(parents=True, exist_ok=True)
    with open(final, "xb") as fh:       # x: never replaces a file
        fh.write(data)
    try:
        store.add_document(chunks, vectors)
    except BaseException:
        final.unlink()
        raise
    return {"document": {"id": doc.doc_id, "title": doc.title},
            "access": access, "passages": len(chunks)}
