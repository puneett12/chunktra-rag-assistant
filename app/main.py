"""FastAPI surface. Interactive docs at http://localhost:8001/docs once running."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import accounts, audit, auth, errors, limits
from app import health as app_health
from app.agent import review
from app.config import settings
from app.generation.answer import answer_question
from app.ingestion import upload
from app.retrieval import store
from app.retrieval.store import IndexMissing
from app.retrieval.search import search
from app.users import UnknownUser, User, find_user, load_users

app = FastAPI(
    title="Chunktra — Enterprise RAG Document Assistant",
    description="Grounded question answering over your own document corpus.",
    version="0.1.0",
    dependencies=[Depends(auth.same_site)],
)


# Read at start-up, so a broken users file stops the API instead of a request.
USERS = load_users(settings.users_path)
app.include_router(auth.router(USERS))
app.add_exception_handler(accounts.AccountError, auth.account_error)


def current_user(x_user: Annotated[str | None, Header()] = None, ticket: auth.Ticket = None) -> User:
    """Who is asking.

    With login on, the session cookie decides (see auth.logged_in).
    With login off, the X-User header is a demo switch, believed as it is. None means guest.
    """
    if settings.require_login:
        return auth.as_user(auth.logged_in(ticket, x_user), USERS)
    try:
        return find_user(USERS, x_user)
    except UnknownUser:
        raise HTTPException(status_code=401, detail="Unknown user") from None


@app.exception_handler(IndexMissing)
def index_missing(_: Request, exc: IndexMissing):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(Exception)
def unexpected(_: Request, exc: Exception):
    return JSONResponse({"detail": errors.report(exc)}, status_code=500)


@app.exception_handler(limits.LimitReached)
def limit_reached(_: Request, exc: limits.LimitReached):
    return JSONResponse({"detail": str(exc)}, status_code=429)


CurrentUser = Annotated[User, Depends(current_user)]


def counted(user: User, what: str):
    """Within this person's limit and the site's. Strangers must not lock an admin out."""
    account = accounts.find(user.id) if settings.require_login else None
    is_admin = account is not None and account.role == auth.ADMIN
    return limits.counted(user.id, what, getattr(settings, f"{what}s_per_day"),
                          0 if is_admin else getattr(settings, f"site_{what}s_per_day"))


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    top_k: int | None = Field(None, ge=1, le=100)
    use_rerank: bool = True


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    top_k: int | None = Field(None, ge=1, le=100)
    use_rerank: bool = True


@app.get("/health")
def health():
    """Ready to answer? If not (503), `problems` says what to do about it."""
    result = app_health.check()
    return JSONResponse(result, status_code=200 if result["ready"] else 503)


@app.get("/users")
def list_users():
    """The demo users to choose from, and which access tags each one holds."""
    if settings.require_login:
        return {"users": []}
    return {"users": [{"id": u.id, "name": u.name, "sees": list(u.tags)} for u in USERS.values()]}


@app.get("/documents")
def list_documents(user: CurrentUser):
    """The documents this user may see. Others are left out without a hint."""
    visible = store.visible_documents(allowed_tags=list(user.tags))
    return {"documents": [{"id": i, "title": title} for i, title in visible.items()]}


@app.exception_handler(upload.UploadError)
def upload_error(_: Request, exc: upload.UploadError):
    status = {upload.TooLarge: 413, upload.Clash: 409}.get(type(exc), 422)
    return JSONResponse({"detail": str(exc)}, status_code=status)


@app.post("/documents", status_code=201)
async def add_document(request: Request, me: auth.Admin,
                       x_file_name: Annotated[str, Header(description="Percent-encoded")],
                       x_file_access: Annotated[str, Header(description="Who may see it: public, hr...")]):
    """Add one document. The body is the file itself. Needs login, admins only.

    The names are headers, not part of the address, because addresses are logged.
    """
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > upload.MAX_BYTES:
            raise upload.TooLarge()
    return await run_in_threadpool(upload.add, auth.as_user(me, USERS), unquote(x_file_name),
                                   bytes(data), x_file_access)


@app.get("/usage")
def my_usage(user: CurrentUser):
    """Your own questions and reviews, by day, for the last 30 days."""
    return {"days": audit.usage(user.id)}


@app.post("/search")
def search_endpoint(req: SearchRequest, user: CurrentUser):
    """Retrieval only -- no LLM. The first thing to check when an answer is wrong."""
    with counted(user, "question"):
        hits = search(req.query, top_k=req.top_k, use_rerank=req.use_rerank,
                      allowed_tags=list(user.tags))
    audit.record(user.id, "search", req.query, [h["meta"]["source_path"] for h in hits])
    return {"query": req.query, "results": hits}


@app.post("/ask")
def ask_endpoint(req: AskRequest, user: CurrentUser):
    """Full pipeline: retrieve, rerank, generate a cited answer.

    If the LLM fails this is a 503, with the passages that were found.
    """
    with counted(user, "question"):
        result = answer_question(req.question, top_k=req.top_k, use_rerank=req.use_rerank,
                                 allowed_tags=list(user.tags))
    audit.record_answer(user.id, req.question, result)
    if result.get("error"):
        return JSONResponse({"detail": result["error"], **result}, status_code=503)
    return result


# --- renewal reviews ----------------------------------------------------------
# A review takes a minute or two, so it runs in the background: start one, then
# ask for it by id until its status is "waiting", then send the decisions.

class ReviewRequest(BaseModel):
    document_id: str = Field(..., min_length=1)


class Decision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    body: str | None = Field(None, max_length=20000, description="The new text, for an edit")


class DecisionRequest(BaseModel):
    decisions: dict[str, Decision] = Field(..., description="One for every draft, by its id")


@app.exception_handler(review.ReviewError)
def review_error(_: Request, exc: review.ReviewError):
    status = {review.NotAvailable: 404, review.Busy: 409}.get(type(exc), 422)
    return JSONResponse({"detail": str(exc)}, status_code=status)


@app.post("/reviews", status_code=202)
def start_review(req: ReviewRequest, user: CurrentUser):
    """Start reviewing one contract. Only one review runs at a time."""
    with counted(user, "review"):
        return {"review_id": review.launch(user, req.document_id), "status": "running"}


@app.get("/reviews")
def my_reviews(user: CurrentUser):
    """Your own reviews, newest first."""
    return {"reviews": review.list_reviews(user)}


@app.get("/reviews/{review_id}")
def get_review(review_id: str, user: CurrentUser):
    """Progress so far, or the finished findings and drafts."""
    return review.open_review(user, review_id)


@app.post("/reviews/{review_id}/decision")
def decide_review(review_id: str, req: DecisionRequest, user: CurrentUser):
    """Approve, edit or reject every draft. Approved ones are saved, never sent."""
    return review.decide(user, review_id,
                         {i: d.model_dump(exclude_none=True) for i, d in req.decisions.items()})
