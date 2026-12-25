"""What the agent can do: list, search and read documents. Nothing else.

The tools are built for one user. Their access tags are fixed inside the
functions and are not a parameter, so the model cannot ask for more. There is
no tool that writes, saves or sends: those steps wait for a person.

Each tool returns text for the model, and the passages themselves as an
"artifact" the model does not see. Later steps check quotes against those.
"""

from __future__ import annotations

import re

from langchain_core.tools import BaseTool, StructuredTool

from app import audit
from app.retrieval import store
from app.retrieval.search import search
from app.users import User

MAX_LISTED = 20
MAX_SECTION = 3000   # characters; a small model loses the thread in more


def section_text(text: str, section: str) -> str | None:
    """One numbered clause in full: "12.3", or "12" with everything under it.

    A contents page also starts lines with clause numbers, so of all the places
    the number appears, the longest is taken: the clause, not its listing.
    """
    parts = [int(p) for p in section.split(".")]

    def heading(numbers: list[int]) -> str:
        # a whole number needs its full stop, or "12 months" would count
        number = r"\.".join(map(str, numbers))
        return rf'^[ \t"]*{number}' + (r"\.(?=\s)" if len(numbers) == 1 else r"\.?(?=\s)")

    # it ends at the next clause: 12.3 stops at 12.4, at 12.5 if 12.4 is
    # missing, or at 13
    up = [heading([*parts[:i], parts[i] + 1]) for i in range(len(parts))]
    stop = re.compile("|".join(up), re.M)
    sibling = re.compile(rf'^[ \t"]*{re.escape(section.rpartition(".")[0])}\.(\d+)\.?(?=\s)', re.M)

    def end(start: int) -> int:
        ends = [m.start() for m in [stop.search(text, start)] if m]
        if len(parts) > 1:
            ends += [m.start() for m in sibling.finditer(text, start) if int(m[1]) > parts[-1]][:1]
        return min(ends, default=len(text))

    bodies = [text[m.start():end(m.end())].strip()
              for m in re.finditer(heading(parts), text, re.M)]
    return max(bodies, key=len) if bodies else None


def build_tools(user: User) -> list[BaseTool]:
    """The agent's three read-only tools, locked to what `user` may see."""
    tags = list(user.tags)

    def titles() -> dict[str, str]:
        return store.visible_documents(allowed_tags=tags)

    def unavailable(document: str) -> tuple[str, list]:
        # the same words whether it is hidden or does not exist
        return (f"No document with the id {document!r} is available. "
                "Use list_documents to find the right id."), []

    def list_documents(name_contains: str = "") -> tuple[str, list]:
        """List documents by name. Use this first, to get a document's id.

        name_contains: words from the document's name, e.g. "abc company". Empty lists all.
        """
        words = name_contains.lower().split()
        found = {d: t for d, t in titles().items()
                 if all(w in f"{d} {t}".lower() for w in words)}
        if not found:
            return f"No document name contains {name_contains!r}.", []
        lines = [f"id: {d}" for d in list(found)[:MAX_LISTED]]
        if len(found) > MAX_LISTED:
            lines.append(f"... and {len(found) - MAX_LISTED} more. Use more specific words.")
        return "\n".join(lines), []

    def search_documents(query: str, document_id: str = "") -> tuple[str, list]:
        """Search for passages about something. Returns the 5 best passages.

        query: what to look for, in the words a contract would use.
        document_id: search only this document. Empty searches all of them.
        """
        document_id = document_id.strip()
        if not query.strip():
            return "The query is empty.", []
        if document_id and document_id not in titles():
            return unavailable(document_id)
        hits = search(query, allowed_tags=tags, doc_ids=[document_id] if document_id else None)
        audit.record(user.id, "agent search", query, [h["meta"]["source_path"] for h in hits])
        if not hits:
            return "Nothing found.", []
        passages = [{"doc_id": h["meta"]["doc_id"], "section": h["meta"]["section"],
                     "text": h["text"]} for h in hits]
        return "\n\n".join(f"[{p['doc_id']}, near section {p['section']}]\n{p['text']}"
                           for p in passages), passages

    def read_section(document_id: str, section: str) -> tuple[str, list]:
        """Read one numbered section of a document in full.

        document_id: the document's id, from list_documents.
        section: its number, e.g. "12.3", or "12" for all of section 12.
        """
        document_id, section = document_id.strip(), section.strip().rstrip(".")
        if document_id not in titles():
            return unavailable(document_id)
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3})*", section):
            return "section must be a number such as 12 or 12.3.", []
        body = section_text(store.document_text(document_id, allowed_tags=tags), section)
        if body is None:
            return f"{document_id} has no section {section}. Try search_documents.", []
        audit.record(user.id, "agent read", f"{document_id} section {section}",
                     [store.source_path(document_id, allowed_tags=tags)])
        shown = body if len(body) <= MAX_SECTION else (
            body[:MAX_SECTION] + "\n[cut here: read a subsection for the rest]")
        return f"[{document_id}, section {section}]\n{shown}", [
            {"doc_id": document_id, "section": section, "text": body[:MAX_SECTION]}]

    return [StructuredTool.from_function(f, response_format="content_and_artifact")
            for f in (list_documents, search_documents, read_section)]
