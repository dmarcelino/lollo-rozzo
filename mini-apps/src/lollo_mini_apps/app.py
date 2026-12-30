"""The two ASGI apps of lollo-mini-apps, one per listener, each with its own
Access application, routes and Authenticator, so a token for one host never
opens the other's pages.

The apps listener (port 8000), on the stack's apps host (<name>-apps.<domain>,
open to anyone who signs in with Google or a one-time PIN):

- `/`: the apps the signed-in person can open (every app for an owner);
- `/a/<id>/`: an app's shell, our page, which frames the app document and
  relays its storage calls, or, for a person with no access, the "no access"
  page with its Request access button; `/a/<id>/doc`, the document, only for
  that frame; `/a/<id>/api`, the shell's JSON calls; `/a/<id>/request`, the
  button's form, which answers the same whatever happens;
- `/static/`: stylesheets, the shell's script and the icon;
- `/mcp`: the agents' tools, on the internal host name only, never tunnelled;
- `/healthz`.

The owner listener (port 8001), on the lollo host under `/mini-apps/` (the
lollo's own Access application, ALLOWED_USERS only): the owners' list of apps,
each app's page and its forms (publish, share, remove a person's entries, restore,
export, delete), and the access requests. It serves no app.

Every route but /mcp and /healthz needs a verified Access JWT for its listener's
audience; every form its origin and a CSRF token; the API Fetch Metadata, the
origin and the token in a header. The service decides per app who may do what
(service.py)."""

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
from lollo_common.notify import NoNotifier
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route

from . import document, icons
from .config import DECLINE_DAYS, INTERNAL_NAME, MAX_GRANTS, REQUEST_DAYS, SNAPSHOTS_KEPT
from .mcp_tools import build_server
from .service import APP_ID, ROLES, Problem, Service, View
from .store import Record

# Where the owner pages live on the lollo host (PROFILE_ROUTES in lib/cloudflare.sh).
OWNER_ROOT = "/mini-apps"

log = logging.getLogger("lollo_mini_apps.app")

PAGE_HEADERS = {
    "content-security-policy": "default-src 'none'; script-src 'none'; style-src 'self'; img-src 'self'; "
    "manifest-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'",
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
    "entries-removed": "Entries removed.",
    "restored": "Restored.",
    "approved": "Approved: they can open the app at their next visit.",
    "declined": f"Declined. They are not told, and can't ask for this app again for {DECLINE_DAYS} days.",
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
    """A record as the SDK gives it; `by`, its author, on `each` records only."""
    if r is None:
        return None
    out = {"id": r.id, "rev": r.rev, "value": r.value}
    return out if r.by is None else {**out, "by": r.by}


class Pages:
    """What every page of one listener shares: its templates (with `root`, where
    its pages and files live, and both origins, for links to the other host),
    its Authenticator, and the checks before a handler runs."""

    def __init__(self, service: Service, authenticator: Authenticator, root: str):
        self.authenticator = authenticator
        self.root = root
        self.env = Environment(
            loader=PackageLoader("lollo_mini_apps", "templates"), autoescape=select_autoescape(default=True)
        )
        self.env.filters["time"] = _fmt_time
        self.env.globals.update(
            root=root,
            apps_origin=service.settings.public_origin,
            owner_home=f"{service.settings.owner_origin}{OWNER_ROOT}/",
        )
        self._lollo_css = stylesheet()
        static_dir = resources.files("lollo_mini_apps") / "static"
        self._app_css = (static_dir / "app.css").read_bytes()

    def render(self, name: str, email: str, status: int = 200, headers: dict[str, str] | None = None, **ctx: Any):
        html = self.env.get_template(name).render(
            email=email, csrf=self.authenticator.csrf_token(email) if email else "", **ctx
        )
        return HTMLResponse(html, status_code=status, headers=headers or PAGE_HEADERS)

    def error(self, message: str, status: int, email: str = "") -> HTMLResponse:
        return self.render("error.html", email, status=status, message=message)

    @staticmethod
    def back(path: str) -> RedirectResponse:
        return RedirectResponse(path, status_code=303, headers=PAGE_HEADERS)

    def page(self, handler: Handler, post: bool = False, asset: bool = False) -> Callable[[Request], Awaitable[Response]]:
        authenticator = self.authenticator

        async def endpoint(request: Request) -> Response:
            try:
                email = await admit(authenticator, request.headers, None if asset else FORM if post else PAGE)
            except AuthError as e:
                log.info("refused %s %s reason=%s", request.method, request.url.path, e.reason)
                return self.error(str(e), e.status)
            if post:
                try:
                    authenticator.check_origin(request.headers)
                    token = (await request.form()).get("csrf")
                    authenticator.check_csrf(email, token if isinstance(token, str) else None)
                except AuthError as e:
                    return self.error(str(e), e.status, email)
            try:
                return await handler(request, email)
            except Problem as e:
                return self.error(_sentence(str(e)), e.status if e.status != 413 else 400, email)
            except FormError as e:
                return self.error(str(e), 400, email)

        return endpoint

    def asset_routes(self) -> list[Route]:
        """The stylesheets and the icon, under `root`/static/."""

        def static(body: bytes, media_type: str) -> Handler:
            async def serve(request: Request, email: str) -> Response:
                return Response(body, media_type=media_type, headers={**PAGE_HEADERS, "cache-control": "no-cache"})

            return serve

        async def icon(request: Request, email: str) -> Response:
            return Response(
                icons.png(192), media_type="image/png", headers={**PAGE_HEADERS, "cache-control": "max-age=86400"}
            )

        return [
            Route(f"{self.root}/static/lollo.css", self.page(static(self._lollo_css, "text/css"), asset=True)),
            Route(f"{self.root}/static/app.css", self.page(static(self._app_css, "text/css"), asset=True)),
            Route(f"{self.root}/static/icon-192.png", self.page(icon, asset=True)),
        ]


def create_app(
    service: Service, authenticator: Authenticator, libs: document.Libraries, notifier: Any = None
) -> Starlette:
    """The apps listener: the apps host's pages, the apps, and the agents' tools."""
    store = service.store
    sender = notifier or NoNotifier()
    pages = Pages(service, authenticator, "")
    shell_js = (resources.files("lollo_mini_apps") / "static" / "shell.js").read_bytes()
    doc_csp = document.document_csp(service.settings.public_origin)

    async def area(request: Request, email: str) -> Response:
        owner = service.is_owner(email)
        return pages.render(
            "area.html",
            email,
            owner=owner,
            apps=store.apps() if owner else [],
            shared=[] if owner else store.apps_shared_with(email),
        )

    async def shell(request: Request, email: str) -> Response:
        try:
            view = service.view(request.path_params["app"], email)
        except Problem as e:
            if service.is_owner(email):
                # Owners see every app anyway: nothing to hide from them.
                return pages.error(_sentence(str(e)), e.status, email)
            # Names nothing, and is the same for an app that does not exist (mini-apps/access-requests).
            return pages.render("denied.html", email, status=403)
        version = store.version(view.app.id, view.version)
        return pages.render(
            "shell.html",
            email,
            headers=SHELL_HEADERS,
            view=view,
            version=version,
            api=f"/a/{view.app.id}/api",
            manage=service.manage_url(view.app.id),
        )

    async def request_access(request: Request, email: str) -> Response:
        """The same answer whether the app exists, the person already asked, was
        declined or hit a limit; the notice goes after it, so the notifications
        service's time never shows in it."""
        app_id = request.path_params["app"]
        stored, notice = service.request_access(app_id, email)
        log.info(
            "access request app=%s outcome=%s", app_id if APP_ID.fullmatch(app_id) else "-", "stored" if stored else "dropped"
        )
        response = pages.render("requested.html", email)
        if notice is not None:
            response.background = BackgroundTask(sender.send, notice)
        return response

    async def app_document(request: Request) -> Response:
        """Only the shell's frame gets the document; a direct visit goes to the shell."""
        app_id = request.path_params["app"]
        try:
            email = await authenticator.email(request.headers)
        except AuthError as e:
            return pages.error(str(e), e.status)
        if not check_frame(request.headers):
            if request.headers.get("sec-fetch-dest") == "document":
                return pages.back(f"/a/{app_id}/")
            return pages.error("This document opens only inside its app's page.", 403, email)
        try:
            view = service.view(app_id, email)
        except Problem as e:
            return pages.error(str(e), e.status)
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
                # no-transform: Cloudflare would otherwise rewrite the email addresses in an app.
                "cache-control": "no-store, no-transform",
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

    async def script(request: Request, email: str) -> Response:
        return Response(shell_js, media_type="text/javascript", headers={**PAGE_HEADERS, "cache-control": "no-cache"})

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
            Route("/", pages.page(area)),
            *pages.asset_routes(),
            Route("/static/shell.js", pages.page(script, asset=True)),
            Route("/a/{app}", to_shell),
            Route("/a/{app}/", pages.page(shell)),
            Route("/a/{app}/doc", app_document),
            Route("/a/{app}/api", api, methods=["POST"]),
            Route("/a/{app}/request", pages.page(request_access, post=True), methods=["POST"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=lifespan,
        # Bodies are capped before anything reads them, MCP calls included (lollo_common.limits).
        middleware=[Middleware(BodyLimit)],
    )


def create_owner_app(service: Service, authenticator: Authenticator) -> Starlette:
    """The owner listener: the owners' pages under /mini-apps/ on the lollo host.
    `authenticator` is the lollo's (CF_LOLLO_AUD, ALLOWED_USERS only); the
    service checks the owner again. No app runs here."""
    store = service.store
    root = OWNER_ROOT
    pages = Pages(service, authenticator, root)

    async def area(request: Request, email: str) -> Response:
        counts = service.pending_counts(email)
        rows = [
            {"app": a, "grants": len(store.grants(a.id)), "requests": counts.get(a.id, 0)} for a in store.apps()
        ]
        return pages.render("owner_area.html", email, rows=rows, requests=sum(counts.values()))

    async def manage(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        plan = service.publish_plan(app_id, email)
        a = plan["app"]
        return pages.render(
            "manage.html",
            email,
            app=a,
            plan=plan,
            grants=service.grants(app_id, email),
            entries=service.entries(app_id, email),
            versions=store.versions(a.id),
            snapshots_kept=SNAPSHOTS_KEPT,
            max_grants=MAX_GRANTS,
            requests=service.pending_counts(email).get(a.id, 0),
            notice=NOTICES.get(request.query_params.get("done", "")),
            url=service.url(a.id),
        )

    def done(app_id: str, what: str) -> RedirectResponse:
        return pages.back(f"{root}/a/{app_id}?done={what}")

    async def publish(request: Request, email: str) -> Response:
        form = await request.form()
        service.publish(request.path_params["app"], email, _number(form.get("version")))
        log.info("published app=%s", request.path_params["app"])
        return done(request.path_params["app"], "published")

    async def share(request: Request, email: str) -> Response:
        form = await request.form()
        service.share(request.path_params["app"], email, form.get("email"), form.get("role"))
        log.info("shared app=%s", request.path_params["app"])
        return done(request.path_params["app"], "shared")

    async def unshare(request: Request, email: str) -> Response:
        form = await request.form()
        service.unshare(request.path_params["app"], email, form.get("email"))
        log.info("unshared app=%s", request.path_params["app"])
        return done(request.path_params["app"], "unshared")

    async def entries_page(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        who, n = service.entries_of(app_id, email, request.query_params.get("person"))
        return pages.render("entries.html", email, app=service.app(app_id), person=who, count=n)

    async def remove_entries(request: Request, email: str) -> Response:
        form = await request.form()
        service.remove_entries(request.path_params["app"], email, form.get("person"))
        log.info("entries removed app=%s", request.path_params["app"])
        return done(request.path_params["app"], "entries-removed")

    async def restore_page(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        n = _number(request.path_params["n"])
        plan = service.restore_plan(app_id, email, n)
        return pages.render("restore.html", email, app=service.app(app_id), plan=plan)

    async def restore(request: Request, email: str) -> Response:
        form = await request.form()
        app_id = request.path_params["app"]
        snap = form.get("snapshot")
        service.restore(app_id, email, _number(request.path_params["n"]), _number(snap) if snap else None)
        log.info("restored app=%s", app_id)
        return done(app_id, "restored")

    async def delete_page(request: Request, email: str) -> Response:
        app_id = request.path_params["app"]
        a = service.app(app_id) if service.is_owner(email) else None
        if a is None:
            raise FormError("Only the app's owner can do this.")
        return pages.render(
            "delete.html", email, app=a, people=store.people_with_data(a.id), grants=len(store.grants(a.id))
        )

    async def delete(request: Request, email: str) -> Response:
        service.delete(request.path_params["app"], email)
        log.info("deleted app=%s", request.path_params["app"])
        return pages.back(f"{root}/")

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

    async def requests_page(request: Request, email: str) -> Response:
        return pages.render(
            "requests.html",
            email,
            requests=service.requests(email),
            roles=ROLES,
            request_days=REQUEST_DAYS,
            notice=NOTICES.get(request.query_params.get("done", "")),
        )

    async def approve(request: Request, email: str) -> Response:
        form = await request.form()
        r = service.approve_request(_number(request.path_params["rid"]), email, form.get("role"))
        log.info("request approved app=%s", r.app)
        return pages.back(f"{root}/requests?done=approved")

    async def decline(request: Request, email: str) -> Response:
        r = service.decline_request(_number(request.path_params["rid"]), email)
        log.info("request declined app=%s", r.app)
        return pages.back(f"{root}/requests?done=declined")

    async def to_area(request: Request) -> Response:
        return RedirectResponse(f"{root}/", status_code=308)

    a = f"{root}/a/{{app}}"
    return Starlette(
        routes=[
            Route(root, to_area),
            Route(f"{root}/", pages.page(area)),
            *pages.asset_routes(),
            Route(a, pages.page(manage)),
            Route(f"{a}/publish", pages.page(publish, post=True), methods=["POST"]),
            Route(f"{a}/share", pages.page(share, post=True), methods=["POST"]),
            Route(f"{a}/unshare", pages.page(unshare, post=True), methods=["POST"]),
            Route(f"{a}/entries", pages.page(entries_page)),
            Route(f"{a}/entries", pages.page(remove_entries, post=True), methods=["POST"]),
            Route(f"{a}/restore/{{n}}", pages.page(restore_page)),
            Route(f"{a}/restore/{{n}}", pages.page(restore, post=True), methods=["POST"]),
            Route(f"{a}/delete", pages.page(delete_page)),
            Route(f"{a}/delete", pages.page(delete, post=True), methods=["POST"]),
            Route(f"{a}/export", pages.page(export, post=True), methods=["POST"]),
            Route(f"{root}/requests", pages.page(requests_page)),
            Route(f"{root}/requests/{{rid}}/approve", pages.page(approve, post=True), methods=["POST"]),
            Route(f"{root}/requests/{{rid}}/decline", pages.page(decline, post=True), methods=["POST"]),
        ],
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
