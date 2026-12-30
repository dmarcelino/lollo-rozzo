"""The ASGI app: the MCP endpoint at /mcp (agents, stack network, lollo-outlook
host only) and the Outlook page at /outlook/ (every route needs a verified Access
JWT of the lollo's application). The page signs the person in to Outlook through
the sign-in browser's stream (signin.py, stream.py), sets the policy and
screening, sets SharePoint's address and sites, connects Teams, sets its level and says
which of its chats agents may have, connects Planner and sets its level and lists, and releases withheld mail."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib import resources
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape
from lollo_common.auth import COOP, FETCH, FORM, PAGE, Authenticator, AuthError, admit
from lollo_common.limits import BodyLimit
from lollo_common.lollo import stylesheet
from lollo_common.mailscreen import Finding, Part, Verdict, not_screened
from lollo_common.text import one_line
from markupsafe import Markup
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request as HttpRequest
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import icons
from .config import PLANNER_TOOL_SECONDS, PREFIX, TEAMS_TOOL_SECONDS
from .guard import Guard
from .levels import (
    LEVELS,
    MAX_PLANS,
    MAX_SITES,
    PLANNER,
    SERVICES,
    SHAREPOINT,
    TEAMS,
    InvalidPolicy,
    is_chat_id,
    is_planner_id,
    plan_of_link,
)
from .mcp_tools import build_server
from .paging import Page
from .panels import HOSTS, SCREENING, Screening, panels
from .planner_client import NotThere, PlannerError
from .planner_reader import title_of
from .screenstore import MAX_TRUSTED, TrustedError
from .service import Service
from .sharepoint_form import tidy
from .sharepoint_tools import AfterAnswer
from .signin import SHAREPOINT as SHAREPOINT_ALONE
from .signin import SigninError
from .signinhosts import HostError
from .stream import Stream, Tickets
from .teams_client import together
from .teams_pace import TeamsError
from .teams_rules import OTHER_KIND, OUTSIDE, PRIVATE, UNKNOWN, Reviewed
from .tokens import LostAccess

log = logging.getLogger("lollo_outlook.app")

SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "cache-control": "no-store",
    "x-frame-options": "DENY",
    **COOP,
}

# Why screening can't be turned on, or isn't working, for the person.
SCREEN_UNSET = (
    "Screening isn't set up on this stack yet. Ask whoever runs your Lettuce to run lolloctl up, "
    "which gives Outlook its key to the mail screen."
)
SCREEN_NO_MODEL = (
    "No model is set for the mail screen. Ask whoever runs your Lettuce to set the mail screen's model "
    "(MAIL_SCREEN_URL and MAIL_SCREEN_MODEL)."
)
SCREEN_UNREACHABLE = "The mail screen can't be reached right now. Try again in a few minutes."

# The screen's reason codes (lollo_common.mailscreen), as the page says them.
CODE_WORDS = {
    "hidden_text": "text hidden from you",
    "invisible_chars": "invisible characters",
    "plain_html_mismatch": "a second version that says something else",
    "addresses_assistant": "text addressed to an AI assistant",
    "reply_to_differs": "replies go to another address",
    "sender_unverified": "the sender could not be verified",
    "steers_assistant": "instructions to an AI assistant",
    "asks_send_data": "asks for data to be sent",
    "asks_forward_external": "asks for mail to be forwarded",
    "asks_credentials": "asks for a password or code",
    "asks_payment_change": "asks for a payment or new bank details",
    "urgency_pressure": "puts you under time pressure",
    "impersonation": "may pretend to be someone else",
}
PART_WORDS = {Part.OWN: "", Part.QUOTED: " (in the quoted text)", Part.FORWARDED: " (in the forwarded message)"}


def reason(finding: Finding) -> str:
    return CODE_WORDS[finding.code] + PART_WORDS[finding.part]


def reasons(verdict: Verdict) -> list[str]:
    if not_screened(verdict):
        return ["it could not be checked"]
    return [reason(f) for f in verdict.findings] or ["the model found it suspicious"]


def reviewed(chat: Reviewed) -> dict[str, Any]:
    """A chat as the page's list shows it."""
    names = ", ".join(chat.names[:CHAT_NAMES])
    if len(chat.names) > CHAT_NAMES:
        names += f" and {len(chat.names) - CHAT_NAMES} more"
    kind = chat.kind[:1].upper() + chat.kind[1:] or "Other"
    return {
        "id": chat.id,
        "markable": is_chat_id(chat.id),
        "private": chat.why == PRIVATE,
        # Offered too while it holds only colleagues, so that it can be taken back.
        "offered": is_chat_id(chat.id) and (chat.allowed or chat.why in (OUTSIDE, UNKNOWN)),
        "allowed": chat.allowed,
        "name": chat.topic or names or "(no name)",
        "kind": f"{kind} with {names}" if chat.topic and names else kind,
        "last": chat.last[:16].replace("T", " "),
        "why": LEFT_OUT_WORDS[chat.why],
    }


Handler = Callable[[HttpRequest, str], Awaitable[Response]]
# The services of the page's one policy form, which sends every one of them: a missing
# one means off. SharePoint, Teams and Planner have forms of their own, so saving the others
# leaves them alone.
PAGE_SERVICES = tuple(service for service in SERVICES if service not in (SHAREPOINT, TEAMS, PLANNER))
# What each of Planner's levels adds, for the person who chooses one. What decides the choice
# is said here and not behind an (i). Constants, never built from a value: Markup isn't escaped.
PLANNER_LEVELS = {
    "readonly": Markup("read <strong>every plan your account can open</strong>, not only the ones you list"),
    "create": Markup("also add tasks, for nobody or for you. Everyone in the plan sees them <strong>under your name</strong>"),
    "edit": "also change tasks assigned only to you: agents can overwrite their title, description and checklist, for good",
    "manage": "also change anyone's tasks, so agents can overwrite your colleagues' too, assign them to the people "
    "listed below, and take people off them",
    "full": "also delete any task, for good",
}
# The same for Teams.
TEAMS_LEVELS = {
    "readonly": "list, read and search those chats",
    "self-messages": Markup(
        "also write to you, in your own chat with yourself. Teams shows these messages <strong>as your own</strong>."
    ),
}
# Why a chat is left out unless it is allowed (teams_rules.py), for the person whose chats they are.
LEFT_OUT_WORDS = {
    "": "",
    PRIVATE: "you keep it private",
    OUTSIDE: "someone from outside your organization is in it",
    UNKNOWN: "its members could not be checked",
    OTHER_KIND: "it is no one-to-one, group or meeting chat",
}
CHAT_NAMES = 10
CHATS_PAGE = "chats page"
PLANS = "plans"
UNKNOWN_PLAN = "(a plan that can't be read right now)"
KIND_WORDS = {"event": "Invitation", "page": "SharePoint page"}
# How agents address the sidecar on the stack network (compose/outlook.yml).
INTERNAL_NAME = "lollo-outlook"


def create_app(service: Service, authenticator: Authenticator, public_origin: str) -> Starlette:
    env = Environment(loader=PackageLoader("lollo_outlook", "templates"), autoescape=select_autoescape(default=True))
    env.globals["base"] = PREFIX

    def render(name: str, email: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        html = env.get_template(name).render(
            email=email,
            csrf=authenticator.csrf_token(email) if email else "",
            services=PAGE_SERVICES,
            levels=LEVELS,
            **ctx,
        )
        return HTMLResponse(html, status_code=status, headers=SECURITY_HEADERS)

    def error(message: str, status: int, email: str = "") -> HTMLResponse:
        return render("error.html", email, status=status, message=message)

    def back() -> RedirectResponse:
        return RedirectResponse(PREFIX + "/", status_code=303, headers=SECURITY_HEADERS)

    def page(handler: Handler, post: bool = False, asset: bool = False) -> Callable[[HttpRequest], Awaitable[Response]]:
        async def endpoint(request: HttpRequest) -> Response:
            is_json = request.headers.get("content-type", "").startswith("application/json")
            try:
                use = None if asset else (FETCH if is_json else FORM) if post else PAGE
                email = await admit(authenticator, request.headers, use)
            except AuthError as e:
                log.info("refused %s %s reason=%s", request.method, request.url.path, e.reason)
                return error(str(e), e.status)
            if post:
                try:
                    authenticator.check_origin(request.headers)
                    token = request.headers.get("x-csrf-token") if is_json else (await request.form()).get("csrf")
                    authenticator.check_csrf(email, token if isinstance(token, str) else None)
                except AuthError as e:
                    return error(str(e), e.status, email)
            return await handler(request, email)

        return endpoint

    # ── pages ────────────────────────────────────────────────────────────
    async def screen_problem() -> str:
        """Why the mail screen can't work now, or ""."""
        if not service.screen.available:
            return SCREEN_UNSET
        status = await service.screen.status()
        if status is None:
            return SCREEN_UNREACHABLE
        return "" if status.model_configured else SCREEN_NO_MODEL

    async def show(
        email: str,
        status: int = 200,
        refused: str = "",
        trusted_text: str | None = None,
        signin_error: str = "",
        hosts_error: bool = False,
        sharepoint_error: str = "",
        sharepoint_form: dict[str, Any] | None = None,
        teams_error: str = "",
        planner_error: str = "",
        planner_form: dict[str, str] | None = None,
    ) -> Response:
        store = service.screening
        items = [
            {
                "key": w.key,
                "kind": KIND_WORDS.get(w.kind, "Email"),
                "is_page": w.kind == "page",
                "mailbox": w.mailbox,
                "sender": w.sender,
                "date": w.date[:16].replace("T", " "),
                "subject": w.subject,
                "level": w.verdict.level,
                "reasons": reasons(w.verdict),
            }
            for w in store.withheld()
        ]
        problem, status_info = await screen_problem(), service.status()
        errors = {
            HOSTS: hosts_error,
            SCREENING: refused,
            SHAREPOINT: sharepoint_error,
            TEAMS: teams_error,
            PLANNER: planner_error,
        }
        unscreened = store.unscreened_last_day()
        return render(
            "page.html",
            email,
            status=status,
            status_info=status_info,
            panels=panels(
                status_info,
                Screening(store.enabled, not problem, len(items), unscreened),
                [name for name, said in errors.items() if said],
            ),
            screen_on=store.enabled,
            screen_problem=problem,
            refused=refused,
            signin_error=signin_error,
            trusted_text="\n".join(store.trusted()) if trusted_text is None else trusted_text,
            max_trusted=MAX_TRUSTED,
            sharepoint_error=sharepoint_error,
            teams_error=teams_error,
            # What the person typed, when it was refused.
            sharepoint_form=sharepoint_form
            or {
                "on": bool(service.policy.sharepoint_hosts),
                "address": service.policy.sharepoint_address,
                "sites": "\n".join(service.policy.sharepoint_sites),
                "shown": "\n".join(service.policy.sharepoint_sites),
                "shown_for": service.policy.sharepoint_address,
            },
            sharepoint_saved=service.policy.sharepoint_address,
            max_sites=MAX_SITES,
            planner_error=planner_error,
            planner_levels=PLANNER_LEVELS,
            teams_levels=TEAMS_LEVELS,
            teams_level_mark=service.teams_level_id(),
            teams_account=service.teams_connect_id(),
            planner_account=service.planner_plans_id(),
            planner_form=planner_form
            or {"level": service.policy.level(PLANNER) or "", "assignees": "\n".join(service.policy.planner_assignees)},
            withheld=items,
            unscreened=unscreened,
        )

    async def index(request: HttpRequest, email: str) -> Response:
        return await show(email)

    async def disconnect(request: HttpRequest, email: str) -> Response:
        await service.disconnect()
        log.info("%s disconnected the Outlook session", email)
        return back()

    async def update_policy(request: HttpRequest, email: str) -> Response:
        form = await request.form()
        body: dict[str, Any] = {"levels": {}}
        for svc in PAGE_SERVICES:
            value = form.get(f"level_{svc}")
            body["levels"][svc] = value if isinstance(value, str) and value else None
        body["allowedRecipients"] = _lines(form.get("allowed_recipients"))
        body["sharedMailboxes"] = _lines(form.get("shared_mailboxes"))
        try:
            service.update_policy(body)
        except InvalidPolicy as e:
            return error(str(e), 400, email)
        log.info("%s updated the Outlook policy", email)
        return back()

    # ── SharePoint ───────────────────────────────────────────────────────
    async def update_sharepoint(request: HttpRequest, email: str) -> Response:
        form = await request.form()
        level, address, sites = (form.get(name) for name in ("sharepoint_level", "sharepoint_address", "sharepoint_sites"))
        on = level == "readonly"
        address = address if isinstance(address, str) else ""
        sites = sites if isinstance(sites, str) else ""
        shown, shown_for = form.get("sharepoint_shown"), form.get("sharepoint_shown_for")
        if not isinstance(shown, str) or not isinstance(shown_for, str):
            shown, shown_for = "\n".join(service.policy.sharepoint_sites), service.policy.sharepoint_address

        async def refused(why: str) -> Response:
            # As typed: a site that stands for part of it shows only with the words below.
            typed = {"on": on, "address": address[:300], "sites": sites[:20_000]}
            typed |= {"shown": shown[:20_000], "shown_for": shown_for[:300]}
            return await show(email, 400, sharepoint_error=f"Nothing was changed. {why}", sharepoint_form=typed)

        read = tidy(address, sites, shown, shown_for)
        if read.elsewhere:
            link, other = read.elsewhere[0]
            return await refused(
                f"{one_line(link, 80)} is on {other}, not on {read.address}. Only sites on your own SharePoint address can be listed."
            )
        if read.unnamed:
            return await refused(
                f"{one_line(read.unnamed[0], 80)} doesn't say which site it is. Open the site and copy the address from there."
            )
        if read.whole:
            listed = "\n".join(read.sites)
            corrected = {"on": on, "address": read.address, "sites": listed, "shown": listed, "shown_for": read.address}
            return await show(
                email,
                400,
                sharepoint_error="Nothing is saved yet. You gave a link to a page or folder, and only a whole site can be listed: "
                f"{', '.join(read.whole)}. Agents may read all of it, not only that page or folder. "
                "If that is right, press Save SharePoint again.",
                sharepoint_form=corrected,
            )
        try:
            await service.update_sharepoint(on, read.address, list(read.sites), sites_for=read.address)
        except InvalidPolicy as e:
            return await refused(str(e))
        log.info("the SharePoint settings were saved on=%s", on)
        return signin_section("sharepoint")

    async def add_site(request: HttpRequest, email: str) -> Response:
        """One site an agent asked for: only one that is offered can be added here."""
        site = (await request.form()).get("site")
        if site not in service.refused_sites():
            return await show(email, 404, sharepoint_error="That site is not offered any more.")
        try:
            service.add_site(str(site))
        except InvalidPolicy as e:
            return await show(email, 400, sharepoint_error=f"The site was not added. {e}")
        log.info("a site an agent asked for was added")
        return signin_section("sharepoint")

    async def sharepoint_signin(request: HttpRequest, email: str) -> Response:
        try:
            await service.signin.begin(SHAREPOINT_ALONE)
        except SigninError as e:
            return await show(email, 409, sharepoint_error=str(e))
        log.info("a SharePoint sign-in was started on the page")
        return signin_section()

    # ── Teams ────────────────────────────────────────────────────────────
    async def teams_connect(request: HttpRequest, email: str) -> Response:
        """Connecting lets agents read, so it counts only for the account the page showed."""
        form = await request.form()
        if service.store.session is not None and form.get("account") != service.teams_connect_id():
            why = "Another mailbox was connected meanwhile, so Teams was not. Press the button again."
            return await show(email, 409, teams_error=why)
        try:
            await service.connect_teams()
        except InvalidPolicy as e:
            return await show(email, 409, teams_error=str(e))
        log.info("Teams is being connected")
        return signin_section("teams")

    async def teams_off(request: HttpRequest, email: str) -> Response:
        await service.turn_off_teams()
        log.info("Teams was turned off")
        return signin_section("teams")

    async def teams_level(request: HttpRequest, email: str) -> Response:
        """How far agents may go in Teams. It counts only for the account and the level that
        were shown."""
        form = await request.form()
        if form.get("account") != service.teams_level_id():
            why = "Another mailbox was connected, or the level was changed on another page"
            return await show(email, 409, teams_error=f"{why}, so nothing was saved. This is how it is now.")
        level = form.get("teams_level")
        try:
            service.set_teams_level(level if isinstance(level, str) else "")
        except InvalidPolicy as e:
            return await show(email, 400, teams_error=f"Nothing was changed. {e}")
        log.info("the Teams level was saved level=%s", service.policy.level(TEAMS))
        return signin_section("teams")

    async def chats_page(email: str, older: str = "", status: int = 200, problem: str = "", saved: bool = False) -> Response:
        """The person's chats, with the ones agents can't have and why. It asks Microsoft,
        so it is a page of its own."""
        teams = service.status()["teams"]
        if not teams["on"] or not service.teams.token:
            return signin_section("teams")
        connection, clears = service.store.connection, service.teams_pages.clears
        at = service.teams_pages.find(older, CHATS_PAGE, connection, False) if older else None
        chats: list[Reviewed] = []
        link, loaded = "", False
        if older and at is None:
            problem = problem or "That list is no longer up to date; these are your recent chats."
        try:
            async with asyncio.timeout(TEAMS_TOOL_SECONDS):
                rows, link = await service.teams_client.chats(at.link if at else "")
                chats = await service.teams_rules.review(rows)
            loaded = True
        except (TeamsError, LostAccess, TimeoutError) as e:
            # Not a 502: Cloudflare shows a page of its own instead of it.
            why = "Teams took too long" if isinstance(e, TimeoutError) else str(e).rstrip(".")
            problem, status = f"Your chats can't be shown: {why}. Reload the page to try again.", max(status, 503)
        more = service.teams_pages.keep(Page(link, CHATS_PAGE, connection, False, {}), clears) if link else ""
        return render(
            "teams.html",
            email,
            status=status,
            teams=teams,
            teams_error=problem,
            saved=saved,
            loaded=loaded,
            # What is saved counts only for the account and the choices that were shown.
            account=service.teams_chats_id(),
            chats=[reviewed(chat) for chat in chats],
            older=at is not None,
            more=more,
        )

    async def teams_chats(request: HttpRequest, email: str) -> Response:
        query = request.query_params
        return await chats_page(email, query.get("older", "")[:100], saved=query.get("saved") == "1")

    async def teams_save(request: HttpRequest, email: str) -> Response:
        """Saves what was ticked, of the chats that were shown."""
        form = await request.form()
        shown, private, offered, allowed = (
            [str(v) for v in form.getlist(name)] for name in ("shown", "private", "offered", "allowed")
        )
        if form.get("account") != service.teams_chats_id():
            why = "Another mailbox was connected, or your choices were changed on another page"
            return await chats_page(email, status=409, problem=f"{why}, so nothing was saved. This is how they are now.")
        try:
            service.set_chats(shown, private, offered, allowed)
        except InvalidPolicy as e:
            return await chats_page(email, status=400, problem=str(e))
        log.info("which chats agents may read was saved")
        return RedirectResponse(f"{PREFIX}/teams?saved=1", status_code=303, headers=SECURITY_HEADERS)

    # ── Planner ──────────────────────────────────────────────────────────
    async def planner_connect(request: HttpRequest, email: str) -> Response:
        try:
            await service.connect_planner()
        except InvalidPolicy as e:
            return await show(email, 409, planner_error=str(e))
        log.info("Planner is being connected")
        return signin_section("planner")

    async def planner_off(request: HttpRequest, email: str) -> Response:
        await service.turn_off_planner()
        log.info("Planner was turned off")
        return signin_section("planner")

    async def update_planner(request: HttpRequest, email: str) -> Response:
        """Planner's level and who agents may assign tasks to."""
        form = await request.form()
        if form.get("account") != service.planner_plans_id():
            return await show(email, 409, planner_error="Another mailbox was connected meanwhile, so nothing was saved.")
        level, assignees = (v if isinstance(v, str) else "" for v in (form.get("planner_level"), form.get("planner_assignees")))
        try:
            service.update_planner(level or None, _lines(assignees))
        except InvalidPolicy as e:
            typed = {"level": level[:20], "assignees": assignees[:20_000]}
            return await show(email, 400, planner_error=f"Nothing was changed. {e}", planner_form=typed)
        log.info("the Planner settings were saved level=%s", level or "off")
        return signin_section("planner")

    async def plan_titles(plans: list[str]) -> list[tuple[str, str]]:
        """The title of each of these plans, as far as they can be read now."""

        async def titled(plan: str) -> tuple[str, str]:
            try:
                return plan, title_of(await service.planner_client.plan(plan))
            except PlannerError:
                return plan, UNKNOWN_PLAN

        return await together(*(titled(plan) for plan in plans))

    async def choose(
        email: str, further: str = "", status: int = 200, problem: str = "", saved: bool = False, link: str = ""
    ) -> Response:
        """The person's plans, with the ones agents may write in ticked. It asks Microsoft, so
        it is a page of its own."""
        planner = service.status()["planner"]
        if not planner["on"] or not service.planner.token:
            return signin_section("planner")
        connection, clears = service.store.connection, service.planner_pages.clears
        at = service.planner_pages.find(further, PLANS, connection, False) if further else None
        listed = list(service.policy.planner_plans)
        plans: list[tuple[str, str]] = []
        following, loaded = "", False
        if further and at is None:
            problem = problem or "That list is no longer up to date; this is its start."
        try:
            async with asyncio.timeout(PLANNER_TOOL_SECONDS):
                rows, following = await service.planner_client.plans(at.link if at else "")
                plans = [(row["id"], title_of(row)) for row in rows if is_planner_id(row.get("id"))]
                if at is None:  # the listed ones Microsoft's list doesn't have, or not yet
                    here = {plan for plan, _ in plans}
                    plans = [*await plan_titles([plan for plan in listed if plan not in here]), *plans]
            loaded = True
        except (PlannerError, LostAccess, TimeoutError) as e:
            why = "Planner took too long" if isinstance(e, TimeoutError) else str(e).rstrip(".")
            problem, status = f"Your plans can't be shown: {why}. Reload the page to try again.", max(status, 503)
            plans = []
        more = service.planner_pages.keep(Page(following, PLANS, connection, False, {}), clears) if following else ""
        return render(
            "planner.html",
            email,
            status=status,
            planner_error=problem,
            saved=saved,
            loaded=loaded,
            account=service.planner_plans_id(),
            plans=[{"id": plan, "title": title, "listed": plan in listed} for plan, title in plans],
            further=at is not None,
            more=more,
            max_plans=MAX_PLANS,
            link=link,
        )

    async def planner_choose(request: HttpRequest, email: str) -> Response:
        query = request.query_params
        return await choose(email, query.get("further", "")[:100], saved=query.get("saved") == "1")

    def plans_saved() -> RedirectResponse:
        return RedirectResponse(f"{PREFIX}/planner?saved=1", status_code=303, headers=SECURITY_HEADERS)

    async def planner_plans(request: HttpRequest, email: str) -> Response:
        """Saves what was ticked, of the plans that were shown."""
        form = await request.form()
        if form.get("account") != service.planner_plans_id():
            return await choose(email, status=409, problem="Another mailbox was connected meanwhile, so nothing was saved.")
        shown, listed = ([str(v) for v in form.getlist(name)] for name in ("shown", "listed"))
        try:
            service.set_plans(shown, listed)
        except InvalidPolicy as e:
            return await choose(email, status=400, problem=f"Nothing was saved. {e}")
        log.info("the plans agents may write in were saved")
        return plans_saved()

    async def planner_add(request: HttpRequest, email: str) -> Response:
        """One plan by its link, which is read here and never opened. Only a plan the account
        can open is added."""
        form = await request.form()
        typed = form.get("link")
        typed = typed[:2000] if isinstance(typed, str) else ""

        async def refused(status: int, why: str) -> Response:
            return await choose(email, status=status, problem=f"The plan was not added. {why}", link=typed)

        if form.get("account") != service.planner_plans_id():
            return await refused(409, "Another mailbox was connected meanwhile.")
        if not (plan := plan_of_link(typed)):
            return await refused(400, "That is not a link to a plan: copy it from the address bar with the plan open in Planner.")
        try:
            async with asyncio.timeout(PLANNER_TOOL_SECONDS):
                await service.planner_client.plan(plan)
            service.add_plan(plan)
        except NotThere:
            return await refused(400, "Microsoft doesn't let your account read it here. Premium plans can't be used.")
        except (PlannerError, LostAccess, TimeoutError):
            return await refused(503, "It could not be checked right now; try again in a minute.")
        except InvalidPolicy as e:
            return await refused(400, str(e))
        log.info("a plan agents may write in was added by its link")
        return plans_saved()

    # ── sign-in ──────────────────────────────────────────────────────────
    tickets = Tickets()
    viewing = {"open": False}

    def signin_section(anchor: str = "signin") -> RedirectResponse:
        return RedirectResponse(f"{PREFIX}/#{anchor}", status_code=303, headers=SECURITY_HEADERS)

    async def signin_start(request: HttpRequest, email: str) -> Response:
        try:
            await service.signin.begin()
        except SigninError as e:
            return await show(email, 409, signin_error=str(e))
        log.info("a sign-in was started on the page")
        return signin_section()

    async def signin_cancel(request: HttpRequest, email: str) -> Response:
        await service.signin.cancel()
        return signin_section()

    async def signin_ticket(request: HttpRequest, email: str) -> Response:
        if not service.signin.signing_in:
            return JSONResponse({"error": "No sign-in is under way."}, status_code=409, headers=SECURITY_HEADERS)
        if viewing["open"]:
            return JSONResponse(
                {"error": "The sign-in is shown in another tab; close it first."}, status_code=409, headers=SECURITY_HEADERS
            )
        return JSONResponse({"ticket": tickets.issue(email), "path": f"{PREFIX}/signin/ws"}, headers=SECURITY_HEADERS)

    async def signin_ws(websocket: WebSocket) -> None:
        try:
            email = await authenticator.email(websocket.headers)
            # Chrome sends no Fetch Metadata on a WebSocket handshake, only Origin,
            # which no page can set: Origin and the ticket (fetched by this page with
            # its form token) are what hold. Headers a browser does send must still
            # say a WebSocket from this site.
            mode, site = websocket.headers.get("sec-fetch-mode"), websocket.headers.get("sec-fetch-site")
            if mode not in (None, "websocket") or site not in (None, "same-origin"):
                raise AuthError("the stream opens only from its own page", reason="fetch")
            if websocket.headers.get("origin") != public_origin:
                raise AuthError("cross-site request refused", reason="fetch")
            if not tickets.redeem(websocket.query_params.get("ticket", ""), email):
                raise AuthError("the stream's ticket is missing, used or expired", reason="ticket")
        except AuthError as e:
            log.info("refused the stream reason=%s", e.reason)
            await websocket.close(code=1008)
            return
        run = service.signin.run
        if viewing["open"] or run is None or not service.signin.signing_in:
            await websocket.close(code=1008)
            return

        async def receive() -> str | bytes | None:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return None
            return message.get("text") if message.get("text") is not None else message.get("bytes") or b""

        viewing["open"] = True
        try:
            await websocket.accept()
            await Stream(
                run,
                lambda: service.signin.outcome,
                lambda: service.signin.step,
                receive,
                websocket.send_text,
                websocket.send_bytes,
            ).run()
        except (WebSocketDisconnect, RuntimeError, OSError) as e:
            log.info("the stream closed: %s", type(e).__name__)
        finally:
            viewing["open"] = False
            try:
                await websocket.close()
            except (RuntimeError, WebSocketDisconnect):
                pass

    async def allow_host(request: HttpRequest, email: str) -> Response:
        host = (await request.form()).get("host")
        try:
            service.hosts.allow(host if isinstance(host, str) else "")
        except HostError as e:
            return await show(email, 400, signin_error=f"The host was not allowed. {e}", hosts_error=True)
        return signin_section("hosts")

    async def remove_host(request: HttpRequest, email: str) -> Response:
        host = (await request.form()).get("host")
        service.hosts.remove(host if isinstance(host, str) else "")
        return signin_section("hosts")

    # ── screening ────────────────────────────────────────────────────────
    def screening_section(anchor: str = "screening") -> RedirectResponse:
        return RedirectResponse(f"{PREFIX}/#{anchor}", status_code=303, headers=SECURITY_HEADERS)

    async def switch_screening(request: HttpRequest, email: str) -> Response:
        on = (await request.form()).get("on") == "1"
        if on and (problem := await screen_problem()):
            return await show(email, 409, refused=f"Screening stays off. {problem}")
        service.set_screening(on)
        log.info("screening switched on=%s", on)
        return screening_section()

    async def set_trusted(request: HttpRequest, email: str) -> Response:
        text = (await request.form()).get("trusted")
        text = text if isinstance(text, str) else ""
        try:
            listed = service.screening.set_trusted(text)
        except TrustedError as e:
            return await show(email, 400, refused=f"The list was not changed. {e}", trusted_text=text[:20_000])
        log.info("trusted senders set count=%s", len(listed))
        return screening_section("trusted")

    async def release(request: HttpRequest, email: str) -> Response:
        key = (await request.form()).get("key")
        key = key if isinstance(key, str) else ""
        if not service.screening.release(key):
            return await show(email, 404, refused="That item is not on the list any more.")
        log.info("released item=%s", key[:32])
        return screening_section("withheld")

    # ── assets ────────────────────────────────────────────────────────────
    def static_file(name: str, media: str) -> Handler:
        data = (resources.files("lollo_outlook") / "static" / name).read_bytes()

        async def handler(request: HttpRequest, email: str) -> Response:
            return Response(data, media_type=media, headers={"cache-control": "no-store"})

        return handler

    def static_bytes(data: bytes, media: str) -> Handler:
        async def handler(request: HttpRequest, email: str) -> Response:
            return Response(data, media_type=media, headers={"cache-control": "no-store"})

        return handler

    def icon(size: int) -> Handler:
        async def handler(request: HttpRequest, email: str) -> Response:
            return Response(icons.png(size), media_type="image/png", headers={"cache-control": "no-store"})

        return handler

    async def healthz(request: HttpRequest) -> Response:
        return PlainTextResponse("ok")

    ui = [
        Route("/", page(index)),
        Route("/disconnect", page(disconnect, post=True), methods=["POST"]),
        Route("/policy", page(update_policy, post=True), methods=["POST"]),
        Route("/sharepoint", page(update_sharepoint, post=True), methods=["POST"]),
        Route("/sharepoint/sites/add", page(add_site, post=True), methods=["POST"]),
        Route("/sharepoint/signin", page(sharepoint_signin, post=True), methods=["POST"]),
        Route("/teams", page(teams_chats)),
        Route("/teams/connect", page(teams_connect, post=True), methods=["POST"]),
        Route("/teams/off", page(teams_off, post=True), methods=["POST"]),
        Route("/teams/level", page(teams_level, post=True), methods=["POST"]),
        Route("/teams/chats", page(teams_save, post=True), methods=["POST"]),
        Route("/planner", page(planner_choose)),
        Route("/planner/connect", page(planner_connect, post=True), methods=["POST"]),
        Route("/planner/off", page(planner_off, post=True), methods=["POST"]),
        Route("/planner/settings", page(update_planner, post=True), methods=["POST"]),
        Route("/planner/plans", page(planner_plans, post=True), methods=["POST"]),
        Route("/planner/plans/add", page(planner_add, post=True), methods=["POST"]),
        Route("/signin/start", page(signin_start, post=True), methods=["POST"]),
        Route("/signin/cancel", page(signin_cancel, post=True), methods=["POST"]),
        Route("/signin/ticket", page(signin_ticket, post=True), methods=["POST"]),
        WebSocketRoute("/signin/ws", signin_ws),
        Route("/signin/hosts/allow", page(allow_host, post=True), methods=["POST"]),
        Route("/signin/hosts/remove", page(remove_host, post=True), methods=["POST"]),
        Route("/screening/switch", page(switch_screening, post=True), methods=["POST"]),
        Route("/screening/trusted", page(set_trusted, post=True), methods=["POST"]),
        Route("/screening/release", page(release, post=True), methods=["POST"]),
        Route("/app.js", page(static_file("app.js", "text/javascript"), asset=True)),
        Route("/panels.js", page(static_file("panels.js", "text/javascript"), asset=True)),
        Route("/sharepoint.js", page(static_file("sharepoint.js", "text/javascript"), asset=True)),
        Route("/lollo.css", page(static_bytes(stylesheet(), "text/css"), asset=True)),
        Route("/app.css", page(static_file("app.css", "text/css"), asset=True)),
        Route("/icon-192.png", page(icon(192), asset=True)),
        Route("/icon-512.png", page(icon(512), asset=True)),
    ]

    mcp_server = build_server(service)
    mcp_app = mcp_server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{INTERNAL_NAME}:*", INTERNAL_NAME],
            allowed_origins=[],
        ),
    )

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            await service.start()
            try:
                yield
            finally:
                await service.aclose()

    async def outlook_root(request: HttpRequest) -> Response:
        return RedirectResponse(PREFIX + "/", status_code=308)

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Route(PREFIX, outlook_root),
            Mount(PREFIX, routes=ui),
            Mount("/", app=AfterAnswer(mcp_app)),
        ],
        lifespan=lifespan,
        # Nothing on the sign-in browser's network gets an answer (guard.py).
        middleware=[Middleware(Guard, network=service.signin_network), Middleware(BodyLimit)],
    )


def _lines(value: Any) -> list[str]:
    """Split a textarea value into non-blank lines."""
    if not isinstance(value, str):
        return []
    return [line.strip() for line in re.split(r"[\r\n,]+", value) if line.strip()]
