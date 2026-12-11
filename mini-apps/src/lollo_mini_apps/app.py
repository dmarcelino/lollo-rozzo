"""The ASGI app on the stack's apps host (<name>-apps.<domain>, its own Access
application, open to anyone who signs in with Google):

- `/`: the Mini Apps area, the owner's apps and the ones shared with the
  signed-in person;
- `/a/<id>/`: an app's shell, our page, which frames the app document and
  relays its storage calls; `/a/<id>/doc`, the document, only for that frame;
  `/a/<id>/api`, the shell's JSON calls; `/a/<id>/manage` and its forms, the
  owner's;
- `/static/`: stylesheets, the shell's script and the icon;
- `/mcp`: the agents' tools, on the internal host name only, never tunnelled;
- `/healthz`.

Every route but /mcp and /healthz needs a verified Access JWT for the apps
audience; every form the apps origin and a CSRF token; the API Fetch Metadata,
the origin and the token in a header. The service decides per app who may do
what (service.py)."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib import resources
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape
from lollo_common.auth import COOP, FETCH, FORM, PAGE, Authenticator, AuthError, admit
from lollo_common.limits import BodyLimit
from lollo_common.lollo import stylesheet
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route

from . import document, icons
from .config import INTERNAL_NAME, MAX_GRANTS, SNAPSHOTS_KEPT
from .mcp_tools import build_server
from .service import Problem, Service, View
from .store import Record

log = logging.getLogger("lollo_mini_apps.app")

PAGE_HEADERS = {
    "content-security-policy": "default-src 'none'; script-src 'none'; style-src 'self'; img-src 'self'; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'",
    "x-content-type-options": "nosniff",
    # same-origin, not no-referrer: with no-referrer browsers send `Origin: null`
    # on form posts, which check_origin must refuse.
    "referrer-policy": "same-origin",
    "cache-control": "no-store",
    "x-frame-options": "DENY",
    **COOP,
}
# The shell: its own script, the app's frame (same origin, sandboxed), its JSON calls.
SHELL_HEADERS = {
    **PAGE_HEADERS,
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; "
    "object-src 'none'",
}
API_HEADERS = {"cache-control": "no-store", "x-content-type-options": "nosniff", **COOP}
CSRF_HEADER = "x-lollo-csrf"

NOTICES = {
    "published": "Published: everyone with access now gets this version.",
    "shared": "Shared.",
    "unshared": "Access removed.",
    "restored": "Restored.",
}

Handler = Callable[[Request, str], Awaitable[Response]]


class FormError(Exception):
    pass


def _fmt_time(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


def check_frame(headers: Any) -> bool:
    """True when the request is the shell's frame loading a document."""
    return (
        headers.get("sec-fetch-dest") == "iframe"
        and headers.get("sec-fetch-site") == "same-origin"
        and headers.get("sec-fetch-mode") == "navigate"
    )


def record_json(r: Record | None) -> dict[str, Any] | None:
    return None if r is None else {"id": r.id, "rev": r.rev, "value": r.value}


def create_app(service: Service, authenticator: Authenticator, libs: document.Libraries) -> Starlette:
    settings = service.settings
    store = service.store
    env = Environment(loader=PackageLoader("lollo_mini_apps", "templates"), autoescape=select_autoescape(default=True))
    env.filters["time"] = _fmt_time
    lollo_css = stylesheet()
    static_dir = resources.files("lollo_mini_apps") / "static"
    app_css = (static_dir / "app.css").read_bytes()
    shell_js = (static_dir / "shell.js").read_bytes()
    doc_csp = document.document_csp(settings.public_origin)

    def render(name: str, email: str, status: int = 200, headers: dict[str, str] | None = None, **ctx: Any):
        html = env.get_template(name).render(
            email=email, csrf=authenticator.csrf_token(email) if email else "", **ctx
        )
        return HTMLResponse(html, status_code=status, headers=headers or PAGE_HEADERS)

    def error(message: str, status: int, email: str = "") -> HTMLResponse:
        return render("error.html", email, status=status, message=message)

    def back(path: str) -> RedirectResponse:
        return RedirectResponse(path, status_code=303, headers=PAGE_HEADERS)

    def page(handler: Handler, post: bool = False, asset: bool = False) -> Callable[[Request], Awaitable[Response]]:
        async def endpoint(request: Request) -> Response:
            try:
                email = await admit(authenticator, request.headers, None if asset else FORM if post else PAGE)
            except AuthError as e:
                log.info("refused %s %s reason=%s", request.method, request.url.path, e.reason)
                return error(str(e), e.status)
            if post:
                try:
                    authenticator.check_origin(request.headers)
                    token = (await request.form()).get("csrf")
                    authenticator.check_csrf(email, token if isinstance(token, str) else None)
                except AuthError as e:
                    return error(str(e), e.status, email)
            try:
                return await handler(request, email)
            except Problem as e:
                return error(_sentence(str(e)), e.status if e.status != 413 else 400, email)
            except FormError as e:
                return error(str(e), 400, email)

        return endpoint

    # -- pages --------------------------------------------------------------------
    async def area(request: Request, email: str) -> Response:
        owner = service.is_owner(email)
        mine = []
        if owner:
            for a in store.apps():
                mine.append({"app": a, "grants": len(store.grants(a.id))})
        shared = [] if owner else store.apps_shared_with(email)
        return render("area.html", email, owner=owner, mine=mine, shared=shared)

    async def shell(request: Request, email: str) -> Response:
        try:
            view = service.view(request.path_params["app"], email)
        except Problem as e:
            return error(str(e)[:1].upper() + str(e)[1:] + ".", e.status, email)
        version = store.version(view.app.id, view.version)
        return render(
            "shell.html",
            email,
            headers=SHELL_HEADERS,
            view=view,
            version=version,
            api=f"/a/{view.app.id}/api",
        )

    async def app_document(request: Request) -> Response:
        """Only the shell's frame gets the document; a direct visit goes to the shell."""
        app_id = request.path_params["app"]
        try:
            email = await authenticator.email(request.headers)
        except AuthError as e:
            return error(str(e), e.status)
        if not check_frame(request.headers):
            if request.headers.get("sec-fetch-dest") == "document":
                return back(f"/a/{app_id}/")
            return error("This document opens only inside its app's page.", 403, email)
        try:
            view = service.view(app_id, email)
        except Problem as e:
            return error(str(e), e.status)
        v = store.version(view.app.id, view.version, html=True)
        assert v is not None
        body = document.build(v.html, v.libraries, libs)
        return HTMLResponse(
            body,
            headers={
                "content-security-policy": doc_csp,
                "permissions-policy": document.PERMISSIONS,
                "x-content-type-options": "nosniff",
                "referrer-policy": "no-referrer",
                "cache-control": "no-store",
                "cross-origin-resource-policy": "same-origin",
            },
        )

    async def api(request: Request) -> Response:
        """The shell's calls for its frame: same origin, from the shell's script, with the token."""
        try:
            email = await admit(authenticator, request.headers, FETCH)
            authenticator.check_origin(request.headers)
            authenticator.check_csrf(email, request.headers.get(CSRF_HEADER))
        except AuthError as e:
            return JSONResponse({"error": {"kind": "denied", "message": str(e)}}, e.status, headers=API_HEADERS)
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict) or not isinstance(body.get("args", {}), dict):
                raise ValueError
            call, args = body.get("call"), body.get("args", {})
        except ValueError:
            return JSONResponse({"error": {"kind": "invalid", "message": "not a call"}}, 400, headers=API_HEADERS)
        try:
            view = service.view(request.path_params["app"], email)
            result = run_call(view, email, call, args)
        except Problem as e:
            err: dict[str, Any] = {"kind": e.kind, "message": str(e)}
            if hasattr(e, "current"):
                err["current"] = record_json(e.current)
            return JSONResponse({"error": err}, e.status, headers=API_HEADERS)
        return JSONResponse({"result": result}, headers=API_HEADERS)

    def run_call(view: View, email: str, call: Any, args: dict[str, Any]) -> Any:
        if call == "whoami":
            return {
                "email": email,
                "role": view.role,
                "version": view.version,
                "draft": view.draft,
                "preview": view.preview,
            }
        if call == "list":
            return [record_json(r) for r in service.list(view, email, args.get("scope"), args.get("collection"))]
        if call == "get":
            return record_json(service.get(view, email, args.get("scope"), args.get("collection"), args.get("id")))
        if call == "put":
            return record_json(
                service.put(
                    view, email, args.get("scope"), args.get("collection"), args.get("id"), args.get("value"),
                    args.get("rev"),
                )
            )
        if call == "delete":
            service.delete_record(
                view, email, args.get("scope"), args.get("collection"), args.get("id"), args.get("rev")
            )
            return None
        raise Problem("unknown call")

    async def manage(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        plan = service.publish_plan(app_id, email)
        a = plan["app"]
        return render(
            "manage.html",
            email,
            app=a,
            plan=plan,
            grants=service.grants(app_id, email),
            versions=store.versions(a.id),
            snapshots_kept=SNAPSHOTS_KEPT,
            max_grants=MAX_GRANTS,
            notice=NOTICES.get(request.query_params.get("done", "")),
            url=service.url(a.id),
        )

    async def publish(request: Request, email: str) -> Response:
        form = await request.form()
        service.publish(request.path_params["app"], email, _number(form.get("version")))
        log.info("published app=%s", request.path_params["app"])
        return back(f"/a/{request.path_params['app']}/manage?done=published")

    async def share(request: Request, email: str) -> Response:
        form = await request.form()
        service.share(request.path_params["app"], email, form.get("email"), form.get("role"))
        log.info("shared app=%s", request.path_params["app"])
        return back(f"/a/{request.path_params['app']}/manage?done=shared")

    async def unshare(request: Request, email: str) -> Response:
        form = await request.form()
        service.unshare(request.path_params["app"], email, form.get("email"))
        log.info("unshared app=%s", request.path_params["app"])
        return back(f"/a/{request.path_params['app']}/manage?done=unshared")

    async def restore_page(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        n = _number(request.path_params["n"])
        plan = service.restore_plan(app_id, email, n)
        return render("restore.html", email, app=service.app(app_id), plan=plan)

    async def restore(request: Request, email: str) -> Response:
        form = await request.form()
        app_id = request.path_params["app"]
        snap = form.get("snapshot")
        service.restore(app_id, email, _number(request.path_params["n"]), _number(snap) if snap else None)
        log.info("restored app=%s", app_id)
        return back(f"/a/{app_id}/manage?done=restored")

    async def delete_page(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        a = service.app(app_id) if service.is_owner(email) else None
        if a is None:
            raise FormError("Only the app's owner can do this.")
        return render("delete.html", email, app=a, people=store.people_with_data(a.id), grants=len(store.grants(a.id)))

    async def delete(request: Request, email: str) -> Response:
        service.delete(request.path_params["app"], email)
        log.info("deleted app=%s", request.path_params["app"])
        return back("/")

    async def export(request: Request, email: str) -> Response:
        out = service.export(request.path_params["app"], email)
        return Response(
            json.dumps(out, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={
                **PAGE_HEADERS,
                "content-disposition": f'attachment; filename="mini-app-{out["app_id"]}.json"',
            },
        )

    def static(body: bytes, media_type: str) -> Handler:
        async def serve(request: Request, email: str) -> Response:
            return Response(body, media_type=media_type, headers={**PAGE_HEADERS, "cache-control": "no-cache"})

        return serve

    async def icon(request: Request, email: str) -> Response:
        return Response(icons.png(192), media_type="image/png", headers={**PAGE_HEADERS, "cache-control": "max-age=86400"})

    async def healthz(request: Request) -> Response:
        return PlainTextResponse("ok")

    async def to_shell(request: Request) -> Response:
        return RedirectResponse(f"/a/{request.path_params['app']}/", status_code=308)

    mcp_app = build_server(service).streamable_http_app(
        stateless_http=True,
        json_response=True,
        # Agents call http://lollo-mini-apps:8000/mcp from the stack network and
        # send no Origin; anything else (the tunnel's host, a browser) is refused.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{INTERNAL_NAME}:*", INTERNAL_NAME],
            allowed_origins=[],
        ),
    )

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/", page(area)),
            Route("/static/lollo.css", page(static(lollo_css, "text/css"), asset=True)),
            Route("/static/app.css", page(static(app_css, "text/css"), asset=True)),
            Route("/static/shell.js", page(static(shell_js, "text/javascript"), asset=True)),
            Route("/static/icon-192.png", page(icon, asset=True)),
            Route("/a/{app}", to_shell),
            Route("/a/{app}/", page(shell)),
            Route("/a/{app}/doc", app_document),
            Route("/a/{app}/api", api, methods=["POST"]),
            Route("/a/{app}/manage", page(manage)),
            Route("/a/{app}/publish", page(publish, post=True), methods=["POST"]),
            Route("/a/{app}/share", page(share, post=True), methods=["POST"]),
            Route("/a/{app}/unshare", page(unshare, post=True), methods=["POST"]),
            Route("/a/{app}/restore/{n}", page(restore_page)),
            Route("/a/{app}/restore/{n}", page(restore, post=True), methods=["POST"]),
            Route("/a/{app}/delete", page(delete_page)),
            Route("/a/{app}/delete", page(delete, post=True), methods=["POST"]),
            Route("/a/{app}/export", page(export, post=True), methods=["POST"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=lifespan,
        # Bodies are capped before anything reads them, MCP calls included (lollo_common.limits).
        middleware=[Middleware(BodyLimit)],
    )


def _number(value: Any) -> int:
    try:
        n = int(str(value))
    except ValueError:
        raise FormError("This form is out of date; reload the page.") from None
    if n < 0:
        raise FormError("This form is out of date; reload the page.")
    return n


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")
