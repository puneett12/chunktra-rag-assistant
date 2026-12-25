"""FastAPI surface. Interactive docs at http://localhost:8001/docs once running."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from app import audit
from app.config import settings
from app.generation.answer import answer_question
from app.generation.llm import health as llm_health
from app.retrieval import store
from app.retrieval.search import search
from app.users import UnknownUser, User, find_user, load_users

app = FastAPI(
    title="Chunktra — Enterprise RAG Document Assistant",
    description="Grounded question answering over your own document corpus.",
    version="0.1.0",
)


# Read at start-up, so a broken users file stops the API instead of a request.
USERS = load_users(settings.users_path)


def current_user(x_user: Annotated[str | None, Header()] = None) -> User:
    """Who is asking, from the X-User header. No header means guest.

    A demo switch, not a login: the header is believed as it is.
    """
    try:
        return find_user(USERS, x_user)
    except UnknownUser:
        raise HTTPException(status_code=401, detail="Unknown user") from None


CurrentUser = Annotated[User, Depends(current_user)]


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3)
    top_k: int | None = None
    use_rerank: bool = True


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=2)
    top_k: int | None = None
    use_rerank: bool = True


@app.get("/health")
def health():
    """Is the index built, and can we reach the model?"""
    return {"index": store.stats(), "llm": llm_health()}


@app.post("/search")
def search_endpoint(req: SearchRequest, user: CurrentUser):
    """Retrieval only -- no LLM. The first thing to check when an answer is wrong."""
    hits = search(req.query, top_k=req.top_k, use_rerank=req.use_rerank,
                  allowed_tags=list(user.tags))
    audit.record(user.id, "search", req.query, [h["meta"]["source_path"] for h in hits])
    return {"query": req.query, "results": hits}


@app.post("/ask")
def ask_endpoint(req: AskRequest, user: CurrentUser):
    """Full pipeline: retrieve, rerank, generate a cited answer."""
    result = answer_question(req.question, top_k=req.top_k, use_rerank=req.use_rerank,
                             allowed_tags=list(user.tags))
    audit.record_answer(user.id, req.question, result)
    return result
