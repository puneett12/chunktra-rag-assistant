"""Signing up, logging in and out, over the API. Only active with REQUIRE_LOGIN=true."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from app import accounts, audit, google, limits
from app.config import settings
from app.generation import llm
from app.users import GUEST, User

SESSION = "chunktra_session"
PENDING = "chunktra_google"
ADMIN = "admin"         # the role in data/users.yaml that may manage people

log = logging.getLogger(__name__)


def as_user(account: accounts.Account, roles: dict[str, User]) -> User:
    """The account's own id with its role's access. A role that is gone means guest."""
    return User(account.id, account.name, roles.get(account.role, roles[GUEST]).tags)


def same_site(request: Request) -> None:
    """Refuse changes asked for by a page on another site, which would carry the cookie.

    Browsers always name the page's site when it changes something; tools such as
    curl do not, and have no cookie to misuse.
    """
    origin = request.headers.get("origin")
    if (settings.require_login and origin and request.method not in ("GET", "HEAD", "OPTIONS")
            and origin != settings.site_origin):
        raise HTTPException(403, f"Open the website at {settings.site_origin} instead.")


def _login_is_on() -> None:
    if not settings.require_login:
        raise HTTPException(404, "Login is turned off.")


def _keep(response: Response, name: str, value: str, seconds: int) -> None:
    # httponly: scripts on the page cannot read it. lax: other sites cannot post with it
    response.set_cookie(name, value, max_age=seconds, httponly=True, samesite="lax",
                        secure=settings.site_origin.startswith("https://"), path="/")


def _welcome(response: Response, account: accounts.Account, old: str | None) -> None:
    accounts.end_session(old)
    _keep(response, SESSION, accounts.start_session(account), accounts.SESSION_DAYS * 86400)


class SignUp(BaseModel):
    name: str
    email: str
    password: str
    invite: str = ""


class LogIn(BaseModel):
    email: str
    password: str


class Name(BaseModel):
    name: str


class NewPassword(BaseModel):
    current: str
    new: str


class Role(BaseModel):
    role: str


Ticket = Annotated[str | None, Cookie(alias=SESSION)]


def logged_in(ticket: Ticket = None,
              x_user: Annotated[str | None, Header()] = None) -> accounts.Account:
    """The account behind the session cookie.

    The X-User header can only be refused, never believed: it lets a page notice
    that somebody else has logged in since it was opened.
    """
    account = accounts.find_session(ticket)
    if account is None or (x_user is not None and x_user != account.id):
        raise HTTPException(401, "Log in to continue.")
    return account


def myself(_: Annotated[None, Depends(_login_is_on)],
           account: Annotated[accounts.Account, Depends(logged_in)]) -> accounts.Account:
    return account


Me = Annotated[accounts.Account, Depends(myself)]


def admin(me: Me) -> accounts.Account:
    if me.role != ADMIN:
        raise HTTPException(403, "Only an admin can do this.")
    return me


Admin = Annotated[accounts.Account, Depends(admin)]


def somebody_else(me: accounts.Account, account_id: str) -> accounts.Account:
    """Admins cannot change themselves here, so there is always one left."""
    if account_id == me.id:
        raise HTTPException(409, "Another admin has to change your account.")
    account = accounts.find(account_id)
    if account is None:
        raise HTTPException(404, "That account does not exist.")
    return account


def router(roles: dict[str, User]) -> APIRouter:
    r = APIRouter(prefix="/auth", tags=["login"])
    on = [Depends(_login_is_on)]

    def shown(account: accounts.Account | None) -> dict | None:
        if account is None:
            return None
        user = as_user(account, roles)
        return {"id": user.id, "name": user.name, "email": account.email, "sees": list(user.tags),
                "admin": account.role == ADMIN, "has_password": account.has_password}

    def person(a: accounts.Account) -> dict:
        return {"id": a.id, "name": a.name, "email": a.email, "role": a.role,
                "has_password": a.has_password}

    @r.get("/me")
    def me(ticket: Ticket = None):
        """Is login on, is Google set up, and who is this?"""
        if not settings.require_login:
            return {"login": False, "google": False, "invite": False, "online_ai": llm.online(), "user": None}
        return {"login": True, "google": google.enabled(), "invite": settings.invite_only, "online_ai": llm.online(),
                "user": shown(accounts.find_session(ticket))}

    @r.post("/signup", dependencies=on, status_code=201)
    def sign_up(req: SignUp, response: Response, ticket: Ticket = None):
        with limits.counted("", "sign-up", 0, settings.sign_ups_per_day):
            account = accounts.sign_up(req.name, req.email, req.password, req.invite)
        _welcome(response, account, ticket)
        return {"user": shown(account)}

    @r.post("/login", dependencies=on)
    def log_in(req: LogIn, response: Response, ticket: Ticket = None):
        account = accounts.log_in(req.email, req.password)
        _welcome(response, account, ticket)
        return {"user": shown(account)}

    @r.post("/logout", dependencies=on)
    def log_out(response: Response, ticket: Ticket = None):
        accounts.end_session(ticket)
        response.delete_cookie(SESSION, path="/")
        return {"user": None}

    @r.post("/name")
    def rename(req: Name, me: Me):
        return {"user": shown(accounts.rename(me, req.name))}

    @r.post("/password")
    def change_password(req: NewPassword, me: Me, response: Response):
        """Ends every other login of this account."""
        accounts.change_password(me, req.current, req.new)
        _welcome(response, me, None)
        return {"user": shown(me)}

    @r.get("/people")
    def people(_: Admin):
        """Every account, and the kinds of access there are. Admins only."""
        return {"people": [person(a) for a in accounts.everyone()],
                "roles": [{"id": u.id, "name": u.name, "sees": list(u.tags)}
                          for u in roles.values()]}

    @r.post("/people/{account_id}/role")
    def change_role(account_id: str, req: Role, me: Admin):
        account = somebody_else(me, account_id)
        if req.role not in roles:
            raise HTTPException(422, "Unknown access.")
        # written down first: no change of access without a record of it
        audit.record(me.id, "access change", f"{account.email}: {account.role} to {req.role}", [])
        return {"person": person(accounts.set_role(account.email, req.role))}

    @r.post("/people/{account_id}/password")
    def reset_password(account_id: str, me: Admin, response: Response):
        """A new random password to hand over. It is shown this once."""
        account = somebody_else(me, account_id)
        if account.has_password:
            audit.record(me.id, "password reset", account.email, [])
        response.headers["Cache-Control"] = "no-store"
        return {"password": accounts.reset_password(account)}

    @r.get("/google", dependencies=on)
    def google_start():
        if not google.enabled():
            raise HTTPException(404, "Google sign-in is not set up.")
        url, pending = google.start()
        response = RedirectResponse(url, status_code=302)
        _keep(response, PENDING, pending, 600)
        return response

    @r.get("/google/callback", dependencies=on)
    def google_finish(code: str | None = None, state: str | None = None, error: str | None = None,
                      pending: Annotated[str | None, Cookie(alias=PENDING)] = None,
                      ticket: Ticket = None):
        if not google.enabled():
            raise HTTPException(404, "Google sign-in is not set up.")
        account, problem = None, None
        try:
            if error:
                problem = "cancelled" if error == "access_denied" else "google"
            else:
                account = accounts.google_log_in(**google.finish(code, state, pending))
        except accounts.EmailTaken:
            problem = "password"
        except accounts.InviteNeeded:
            problem = "invite"
        except (google.GoogleError, accounts.AccountError) as e:
            log.warning("Google sign-in failed: %s", e)
            problem = "google"
        # only our own short codes go in the address, never text from outside
        target = f"/login?problem={problem}" if problem else "/"
        response = RedirectResponse(settings.site_origin + target, status_code=302)
        response.delete_cookie(PENDING, path="/")
        if account:
            _welcome(response, account, ticket)
        return response

    return r


def account_error(_: Request, exc: accounts.AccountError) -> JSONResponse:
    status = {accounts.WrongLogin: 401, accounts.TooManyTries: 429,
              accounts.EmailTaken: 409, accounts.InviteNeeded: 403}.get(type(exc), 422)
    return JSONResponse({"detail": str(exc)}, status_code=status)
