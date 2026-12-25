"""The finished website and the API behind one address, for people outside.

    /       the built website (web/out)
    /api    the API (app.main)

Started by scripts/public.py. It listens on this computer only; a tunnel such as
Tailscale Funnel gives it a public https address.
"""

from __future__ import annotations

from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from app import health
from app.config import settings

MAX_BODY = 1024 * 1024
UPLOAD = "/api/documents"       # has its own limit, and reads nothing before checking for an admin
HIDDEN = {"/api/docs", "/api/redoc", "/api/openapi.json"}


LIMITS = ("questions_per_day", "reviews_per_day", "site_questions_per_day",
          "site_reviews_per_day", "sign_ups_per_day")


class NotSafe(RuntimeError):
    """The settings would let strangers in, or let them use up the computer."""


class Site(StaticFiles):
    """Finds /login in login.html, as the website is built."""

    async def get_response(self, path, scope):
        try:
            response = await super().get_response(path, scope)
            if response.status_code != 404:
                return self._keep(path, response)
        except HTTPException as e:
            if e.status_code != 404:
                raise
        page = f"{path.rstrip('/')}.html"
        if self.lookup_path(page)[1] is None:
            page = "404.html"
        response = await super().get_response(page, scope)
        if page == "404.html":
            response.status_code = 404
        return self._keep(page, response)

    @staticmethod
    def _keep(path, response):
        # built files have a new name whenever they change; pages do not
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if path.startswith("_next/static/") else "no-cache")
        return response


class Guard:
    """What only matters once strangers can reach the server."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def careful(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Frame-Options"] = "DENY"         # no other site may show ours in a frame
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
            await send(message)

        early = await self._answer(scope)
        await (early or self.app)(scope, receive, careful)

    @staticmethod
    async def _answer(scope):
        path = scope["path"].rstrip("/")
        if path in HIDDEN:
            return JSONResponse({"detail": "Not Found"}, 404)
        if path == "/api/health":       # without the folders and models it normally names
            ready = (await run_in_threadpool(health.check))["ready"]
            return JSONResponse({"ready": ready}, 200 if ready else 503)
        headers = Headers(scope=scope)
        # FastAPI reads a whole body into memory before it checks who sent it
        if path != UPLOAD:
            if "transfer-encoding" in headers:
                return JSONResponse({"detail": "Say how long the request is."}, 411)
            size = headers.get("content-length", "0")
            if not size.isdecimal() or int(size) > MAX_BODY:
                return JSONResponse({"detail": "That is too long."}, 413)
        return None


def build(site: Path) -> Guard:
    """The app to serve. Refuses to go without login or limits."""
    if not settings.require_login:
        raise NotSafe("The public version needs REQUIRE_LOGIN=true.")
    for name in LIMITS:
        if getattr(settings, name) <= 0:
            raise NotSafe(f"The public version needs {name.upper()} above 0.")
    if not (site / "index.html").is_file():
        raise NotSafe("The website is not built yet. Run: make public-setup")
    from app.main import app as api
    return Guard(Starlette(routes=[Mount("/api", api), Mount("/", Site(directory=site, html=True))]))
