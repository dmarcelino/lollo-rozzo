"""The ASGI app: the callers' API under /screen/v1/ (a token per caller, no
Access, never routed by the tunnel) and /healthz.

- POST /screen/v1/check: a ScreenRequest as JSON (lollo_common.mailscreen's
  parse_request), at most MAX_REQUEST_BODY bytes (BodyLimit answers 413 before
  anything reads more); the answer is response_json(caller_ref, verdict).
- GET /screen/v1/status: Status (a model configured; when it last answered).
- GET /healthz: ok, and whether a model is configured; nothing else.

Both API routes go through guard_sources: no Origin or tunnel header, and one of
the callers' tokens (SCREEN_TOKEN_<SOURCE>). Each email is forgotten once its
answer is sent; the log line holds only the caller, the level, the codes,
whether the verdict is complete and the time taken.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from lollo_common.executor import BadRequest, error, guard_sources
from lollo_common.limits import BodyLimit
from lollo_common.mailscreen import (
    CHECK_PATH,
    MAX_REQUEST_BODY,
    SCREEN_PREFIX,
    STATUS_PATH,
    ScreenError,
    parse_request,
    response_json,
)
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .config import Settings
from .screen import Screener

log = logging.getLogger("lollo_mail_screen")

NO_STORE = {"cache-control": "no-store"}
# Every route but the check carries no body worth the name.
MAX_OTHER_BODY = 4 * 1024


def create_app(
    settings: Settings,
    screener: Screener,
    clock: Callable[[], float] = time.monotonic,
    on_shutdown: Callable[[], object] | None = None,
) -> Starlette:
    async def check(request: Request) -> Response:
        started = clock()
        source = request.state.source
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise BadRequest()
        body = await request.body()
        try:
            req = parse_request(json.loads(body))
        except (ValueError, RecursionError, ScreenError, TypeError) as e:
            # ScreenError's message never quotes the input, but none is logged.
            raise BadRequest() from e
        try:
            verdict = await screener.screen(req, source)
        except Exception as e:
            # Never the exception's message or traceback: either could quote the email.
            log.error("screen error caller=%s type=%s", source, type(e).__name__)
            return error(500, "screening failed")
        log.info(
            "screened caller=%s level=%s codes=%s complete=%s ms=%d",
            source,
            verdict.level,
            ",".join(f.tag() for f in verdict.findings) or "-",
            "yes" if verdict.complete else "no",
            round((clock() - started) * 1000),
        )
        return JSONResponse(response_json(req.caller_ref, verdict), headers=NO_STORE)

    async def status(request: Request) -> Response:
        return JSONResponse(screener.status().to_json(), headers=NO_STORE)

    if settings.tokens:
        guarded = guard_sources(SCREEN_PREFIX, settings.tokens)
        check_endpoint, status_endpoint = guarded(check), guarded(status)
    else:

        async def nobody(request: Request) -> Response:
            # No caller has a token: nobody may call.
            return error(401, "unauthorized")

        check_endpoint = status_endpoint = nobody

    async def healthz(request: Request) -> Response:
        return JSONResponse({"ok": True, "model_configured": settings.model_configured}, headers=NO_STORE)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        yield
        if on_shutdown is not None:
            result = on_shutdown()
            if hasattr(result, "__await__"):
                await result  # type: ignore[misc]

    return Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route(CHECK_PATH, check_endpoint, methods=["POST"]),
            Route(STATUS_PATH, status_endpoint, methods=["GET"]),
        ],
        lifespan=lifespan,
        # Bodies are capped before anything reads them (lollo_common.limits):
        # a check at MAX_REQUEST_BODY, anything else far lower.
        middleware=[Middleware(BodyLimit, default=MAX_OTHER_BODY, routes={CHECK_PATH: MAX_REQUEST_BODY})],
    )
