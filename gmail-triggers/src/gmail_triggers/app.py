"""The ASGI app: the Gmail triggers pages under /gmail-triggers on the lollo's
host (every route needs a verified Access JWT, every POST the lollo's Origin
and a CSRF token), the screening page and its forms at /gmail-triggers/screening,
the executor's API at /executor/v1/ (executor_api.py; token, no Access) and
/healthz. The pages need no JavaScript."""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import replace
from importlib import resources
from typing import Any

import anyio
from jinja2 import Environment, PackageLoader, select_autoescape
from lollo_common.auth import COOP, FORM, PAGE, Authenticator, AuthError, admit
from lollo_common.executor import AGENT_ID, CONVERSATION_ID
from lollo_common.limits import BodyLimit
from lollo_common.lollo import stylesheet
from lollo_common.mailscreen import Verdict
from lollo_common.screenclient import ScreenClient
from lollo_common.text import encodable, one_line, visible
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route

from . import icons
from .config import (
    CATCH_UP_SECONDS,
    DEFAULT_MAX_PER_HOUR,
    HEARTBEAT_STALE_SECONDS,
    LOST_AFTER_SECONDS,
    MAX_LABELS,
    MAX_LISTED_MESSAGES,
    MAX_MAX_PER_HOUR,
    MAX_PENDING_PER_RULE,
    MAX_RULE_NAME,
    MAX_RULE_PROMPT,
    MAX_RULES,
    MAX_SENDERS,
    MAX_SUBJECT,
    MAX_TRUSTED_SENDERS,
    NEW_SENDERS_PER_DAY,
    PREFIX,
    SCREEN_KEEP_SECONDS,
)
from .executor_api import executor_routes
from .google import LABEL_ID, MESSAGE_ID, QUARANTINE_LABEL, Google, GoogleUnavailable, Label, Status, WriteFailed
from .matcher import ADDRESS
from .poller import Poller
from .screening import write
from .store import GAP_DROPPED, GAP_OLDER, GAP_PAUSED, GAP_SKIPPED, RULE_ID, Agent, Flagged, Rule, Store
from .triggers import local_time, send_test

log = logging.getLogger("gmail_triggers.ui")

SECURITY_HEADERS = {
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

Handler = Callable[[Request, str], Awaitable[Response]]

# Gmail system labels worth a trigger, with the names Gmail shows.
SYSTEM_LABELS = {
    "INBOX": "Inbox",
    "IMPORTANT": "Important",
    "CATEGORY_PERSONAL": "Primary",
    "CATEGORY_UPDATES": "Updates",
    "CATEGORY_SOCIAL": "Social",
    "CATEGORY_PROMOTIONS": "Promotions",
    "CATEGORY_FORUMS": "Forums",
}

EXAMPLES = [
    (
        "Invoices to notes",
        "Read the new emails. For each invoice or bill, note the sender, amount and due date in my memory, "
        "then tell me in one line what came in.",
    ),
    (
        "Summary",
        "Summarise each new email in two sentences and tell me whether any of them needs an answer today.",
    ),
    (
        "Draft replies",
        "Draft a short, polite reply to each new email and leave it in Gmail drafts for me to review. "
        "Don't send anything.",
    ),
]

NOTICES = {
    "saved": "Trigger saved.",
    "saved-specific": (
        "Trigger saved. Send a test from its History and check that the reply shows in that conversation: "
        "a wrong conversation id is accepted all the same."
    ),
    "deleted": "Trigger deleted.",
    "test": "Test request sent. It shows below once Lettuce picks it up (within a minute or two).",
    "screen-on": "Screening is on. New mail in your inbox is checked from now on.",
    "screen-off": "Screening is off. Mail is no longer checked; labels already on mail stay.",
    "spam-on": "High-confidence mail from senders you don't trust will be moved to Spam.",
    "spam-off": "High-confidence mail will stay in your inbox, labelled Lollo/Suspect.",
    "trusted": "Trusted senders saved.",
    "released": "Released. Its triggers run at their next check, within their hourly limit.",
    "released-spam": "Back in your inbox, labelled Lollo/Suspect. Its triggers run at their next check.",
    "dismissed": "Dismissed. Its triggers won't run for it; the mail stays in Gmail.",
    "gone": "Gmail no longer has that email, so there was nothing to release.",
}

# Where a trigger's runs go. SPECIFIC is the form's word for a conversation id the
# person typed (asked of the agent, which has it as $LETTA_CONVERSATION_ID); the
# rule stores the id itself. Only its shape is checked, here and in the executor:
# nothing checks that it is a conversation of the rule's agent (letta-code 0.34.67
# doesn't when the task fires), so a changed agent must not keep the old id.
SPECIFIC = "specific"
CONVERSATIONS = {
    "new": "A new conversation each time",
    "default": "The agent's main conversation",
    SPECIFIC: "A specific conversation",
}
# What a typed conversation id may be when it is shown again, wrong.
MAX_TYPED_CONVERSATION = 200

GOOGLE_BANNERS = {
    Status.NOT_CONNECTED: (
        "bad",
        "Google isn't connected",
        "Connect your Google account in Lettuce, under Settings -> Google. Nothing is checked until then.",
    ),
    Status.DISABLED: (
        "warn",
        "Google is switched off",
        "Gmail isn't checked while Google is off (or not set up) in Lettuce's Settings -> Google.",
    ),
    Status.GMAIL_NOT_GRANTED: (
        "bad",
        "Gmail isn't allowed",
        "In Lettuce's Settings -> Google, allow Gmail (reading is enough) and connect again if asked.",
    ),
    Status.RECONNECT: (
        "bad",
        "Google needs reconnecting",
        "Google no longer accepts the saved sign-in. Reconnect in Lettuce's Settings -> Google.",
    ),
    Status.ERROR: ("warn", "Gmail couldn't be checked", "Trying again at the next check."),
}

STATUS_TEXT = {
    "queued": ("", "Waiting for Lettuce"),
    "claimed": ("", "Sent to Lettuce"),
    "ok": ("ok", "Task created"),
    "failed": ("bad", "Failed"),
    "lost": ("bad", "Lost"),
}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")


def _clean(value: Any, repl: str) -> str:
    """Form text without control characters (tab and newline kept) or invisible ones (`visible`)."""
    return visible(_CONTROL.sub(repl, encodable(str(value))))
_SEPARATORS = re.compile(r"[\s,;]+")

# What the screening page says about the screen, from ScreenClient.status().
SCREEN_UNSET = (
    "Screening isn't set up on this stack yet. Ask whoever runs your Lettuce to run lolloctl up, "
    "which gives Gmail triggers its key to the mail screen."
)
SCREEN_NO_MODEL = (
    "No model is set for the mail screen. Ask whoever runs your Lettuce to set the mail screen's model "
    "(MAIL_SCREEN_URL and MAIL_SCREEN_MODEL), then turn screening on."
)
SCREEN_UNREACHABLE = "The mail screen can't be reached right now. Try again in a few minutes."
READ_ONLY = (
    "Gmail is read-only in Lettuce's Settings -> Google, so screening can't label mail or move it to Spam. "
    "It still checks new mail, holds trigger runs for flagged mail and tells agents what it found. "
    'To let it label and move mail, raise Gmail to "organize" in Settings -> Google. '
    "That level also lets your agents change labels and move mail themselves, through the Google tools they can reach."
)


def _status_text(status: str) -> tuple[str, str]:
    return STATUS_TEXT.get(status, ("", status))


def chosen_conversation(rule: Rule) -> tuple[str, str]:
    """The form's choice for where the rule runs, and the id in its box."""
    if rule.conversation in CONVERSATIONS and rule.conversation != SPECIFIC:
        return rule.conversation, ""
    return SPECIFIC, rule.conversation


class FormError(Exception):
    pass


def gap_times(gap: dict[str, Any]) -> tuple[str, str]:
    """Between which times mail was not checked, as shown. A GAP_OLDER ends where
    the caught-up mail begins."""
    end = gap["end"] - (CATCH_UP_SECONDS if gap["kind"] == GAP_OLDER else 0)
    return local_time(gap["start"]), local_time(end)


def gap_text(gap: dict[str, Any]) -> tuple[str, str]:
    """The notice's title and text."""
    start, end = gap_times(gap)
    n = gap["skipped"]
    if gap["kind"] == GAP_DROPPED:
        return "Some matched mail wasn't sent", (
            f"{n} matched email{'s' if n != 1 else ''} around {end} {'were' if n != 1 else 'was'} dropped: "
            f"more than {MAX_PENDING_PER_RULE} were waiting for one trigger. "
            "Raise its runs per hour, or narrow its labels or senders."
        )
    title = "Some mail wasn't checked"
    if gap["kind"] == GAP_SKIPPED and gap["start"] < gap["end"]:
        # A catch-up after an outage: the newest were checked.
        return title, (
            f"{n} new message{'s' if n != 1 else ''} between {start} and {end} {'were' if n != 1 else 'was'} "
            "not checked: too many arrived while Google was unavailable. The oldest were skipped."
        )
    if gap["kind"] == GAP_SKIPPED:
        return title, (
            f"{n} new message{'s' if n != 1 else ''} around {end} {'were' if n != 1 else 'was'} not checked: "
            "too many arrived at once."
        )
    if gap["kind"] == GAP_PAUSED:
        return title, (
            f"Mail between {start} and {end} was not checked while Google was unavailable. "
            "Old mail is not replayed; checking continues from now."
        )
    if gap["kind"] == GAP_OLDER:
        return title, (
            f"Mail between {start} and {end} was not checked: Google's sign-in had expired. "
            f"Newer mail, from the {CATCH_UP_SECONDS // 3600} hours before you reconnected, was checked"
            + (f", except {n} message{'s' if n != 1 else ''}: too many arrived at once." if n else ".")
        )
    return title, (
        f"Mail between {start} and {end} was not checked (Gmail's change history had expired). "
        "Checking continues from now."
    )


def parse_trusted(text: str) -> tuple[list[str], str]:
    """The addresses typed into the trusted-sender form, lowercased, and what is
    wrong with them ("" when nothing is). Full addresses only: never a domain."""
    entries = list(dict.fromkeys(s.lower() for s in _SEPARATORS.split(_clean(text, " ")) if s))
    if not entries:
        return [], "Type an address to add."
    for entry in entries:
        if entry.startswith("@") or ("@" not in entry and "." in entry):
            return [], f"Give a full address, like hal@example.com: a whole domain ({entry[:80]}) can't be trusted."
        if not ADDRESS.fullmatch(entry):
            return [], f"Not an email address: {entry[:80]}"
    if len(entries) > MAX_TRUSTED_SENDERS:
        return [], f"List at most {MAX_TRUSTED_SENDERS} trusted senders."
    return entries, ""


def shown_codes(verdict: Verdict | None) -> str:
    """A verdict's level and codes for the page, e.g. `high: hidden_text@forwarded`."""
    if verdict is None:
        return "unscreened"
    codes = ", ".join(f.tag() for f in verdict.findings)
    return f"{verdict.level}: {codes}" if codes else str(verdict.level)


def days_left(at: int, now: int) -> int:
    """Days until Gmail empties a mail moved to Spam at `at` (it keeps Spam 30 days)."""
    return max(0, (at + SCREEN_KEEP_SECONDS - now) // 86400)


def label_choices(gmail_labels: list[Label] | None, rule: Rule) -> list[dict[str, Any]]:
    """Checkbox rows: Gmail's labels when known, plus whatever the rule has that Gmail no longer lists."""
    chosen = set(rule.label_ids)
    rows: list[dict[str, Any]] = []
    if gmail_labels is not None:
        by_id = {lb.id: lb for lb in gmail_labels}
        for lid, name in SYSTEM_LABELS.items():
            if lid in by_id:
                rows.append({"id": lid, "name": name, "checked": lid in chosen})
        users = sorted((lb for lb in gmail_labels if lb.type == "user"), key=lambda lb: lb.name.lower())
        rows += [{"id": lb.id, "name": lb.name, "checked": lb.id in chosen} for lb in users]
    listed = {r["id"] for r in rows}
    for lid in rule.label_ids:
        if lid not in listed:
            name = rule.label_names.get(lid) or SYSTEM_LABELS.get(lid, lid)
            note = "" if gmail_labels is None else " (no longer in Gmail)"
            rows.append({"id": lid, "name": name + note, "checked": True})
    return rows


def parse_rule(
    form: Any, current: Rule | None, gmail_labels: list[Label] | None, agents: list[Agent] | None
) -> tuple[Rule, list[str]]:
    """The submitted form as a Rule (for re-display) and what is wrong with it."""
    problems: list[str] = []

    name = " ".join(_clean(form.get("name", ""), " ").split())
    if not name:
        problems.append("Give the trigger a name.")
    elif len(name) > MAX_RULE_NAME:
        problems.append(f"Keep the name under {MAX_RULE_NAME} characters.")

    # Labels: from Gmail's list, or (when Gmail can't be asked) ones the rule already had.
    known: dict[str, str] = {}
    if gmail_labels is not None:
        known = {lb.id: SYSTEM_LABELS.get(lb.id, lb.name) for lb in gmail_labels}
    if current is not None:
        for lid in current.label_ids:
            known.setdefault(lid, current.label_names.get(lid, lid))
    label_ids = [str(v) for v in dict.fromkeys(form.getlist("labels"))]
    label_ids = [lid for lid in label_ids if LABEL_ID.fullmatch(lid) and lid in known]
    if not label_ids:
        problems.append("Choose at least one label.")
    elif len(label_ids) > MAX_LABELS:
        problems.append(f"Choose at most {MAX_LABELS} labels.")

    senders_text = str(form.get("senders", ""))
    senders = list(dict.fromkeys(s.lower() for s in _SEPARATORS.split(senders_text) if s))
    bad = [s for s in senders if not ADDRESS.fullmatch(s)]
    if bad:
        problems.append(f"Not an email address: {bad[0][:80]}")
    if len(senders) > MAX_SENDERS:
        problems.append(f"List at most {MAX_SENDERS} senders.")
    # Who may set it off is the person's explicit choice: a list, or anyone.
    anyone = form.get("anyone") == "on"
    if anyone and senders:
        problems.append('Leave "Only from" empty when anyone may set this off, or turn the switch off.')
    elif not anyone and not senders:
        problems.append('List who may set this off under "Only from", or turn on "Anyone may set this off".')

    agent_id = str(form.get("agent_id", ""))
    agent_name = ""
    snapshot = {a.id: a.name for a in agents} if agents is not None else {}
    if current is not None and current.agent_id:
        snapshot.setdefault(current.agent_id, current.agent_name)
    if not AGENT_ID.fullmatch(agent_id) or agent_id not in snapshot:
        problems.append("Choose an agent.")
        agent_id = agent_id if AGENT_ID.fullmatch(agent_id) else ""
    else:
        agent_name = snapshot[agent_id]

    conversation = str(form.get("conversation", ""))
    if conversation == SPECIFIC:
        # Agents often quote what they print: `conv-...` or "conv-...".
        typed = _clean(form.get("conversation_id", ""), "").strip().strip("`'\"").strip()
        # Kept as typed (clipped) so a wrong one is shown again; saved only when valid.
        conversation = typed[:MAX_TYPED_CONVERSATION]
        if not typed:
            problems.append("Paste the conversation id the agent gave you.")
        elif typed in CONVERSATIONS:
            problems.append(f'"{typed}" is a choice above, not a conversation id: choose it there instead.')
        elif not CONVERSATION_ID.fullmatch(typed):
            problems.append("That isn't a conversation id: ask the agent again and paste exactly what it shows.")
        elif (
            current is not None
            and agent_name
            and agent_id != current.agent_id
            and typed == chosen_conversation(current)[1]
        ):
            problems.append(
                f"That conversation is with {current.agent_name or current.agent_id}: ask {agent_name} for one of "
                "its conversations, or choose another option."
            )
    elif conversation not in CONVERSATIONS:
        problems.append("Choose where the agent answers.")
        conversation = "new"

    prompt = _clean(str(form.get("prompt", "")).replace("\r\n", "\n"), "").strip()
    if not prompt:
        problems.append("Say what the agent should do.")
    elif len(prompt) > MAX_RULE_PROMPT:
        problems.append(f"Keep the instructions under {MAX_RULE_PROMPT} characters.")

    try:
        max_per_hour = int(str(form.get("max_per_hour", "")).strip())
        if not 1 <= max_per_hour <= MAX_MAX_PER_HOUR:
            raise ValueError
    except ValueError:
        problems.append(f"Runs per hour must be a number from 1 to {MAX_MAX_PER_HOUR}.")
        max_per_hour = DEFAULT_MAX_PER_HOUR

    rule = Rule(
        id=current.id if current else "",
        enabled=current.enabled if current else True,
        created=current.created if current else 0,
        name=name[:MAX_RULE_NAME],
        label_ids=label_ids[:MAX_LABELS],
        label_names={lid: known[lid] for lid in label_ids[:MAX_LABELS]},
        senders=senders[:MAX_SENDERS],
        anyone=anyone,
        set_aside=current.set_aside if current else 0,
        verified_only=form.get("verified") == "on",
        agent_id=agent_id,
        agent_name=agent_name,
        conversation=conversation,
        prompt=prompt[:MAX_RULE_PROMPT],
        max_per_hour=max_per_hour,
    )
    return rule, problems


def create_app(
    store: Store,
    google: Google,
    authenticator: Authenticator,
    executor_token: str,
    poller: Poller | None = None,
    screen: ScreenClient | None = None,
    allowed_users: Iterable[str] = (),
) -> Starlette:
    # Without a screen client (no SCREEN_TOKEN) screening is unavailable.
    screen = screen or ScreenClient("", "")
    env = Environment(loader=PackageLoader("gmail_triggers", "templates"), autoescape=select_autoescape(default=True))
    env.filters["time"] = local_time
    env.filters["line"] = lambda value: one_line(value, MAX_SUBJECT)
    env.globals.update(
        base=PREFIX,
        status_text=_status_text,
        conversations=CONVERSATIONS,
        chosen_conversation=chosen_conversation,
        max_typed_conversation=MAX_TYPED_CONVERSATION,
    )
    lollo_css = stylesheet()
    app_css = (resources.files("gmail_triggers") / "static" / "app.css").read_bytes()

    def render(name: str, email: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        html = env.get_template(name).render(email=email, csrf=authenticator.csrf_token(email) if email else "", **ctx)
        return HTMLResponse(html, status_code=status, headers=SECURITY_HEADERS)

    def error(message: str, status: int, email: str = "") -> HTMLResponse:
        return render("error.html", email, status=status, message=message)

    def back(path: str) -> RedirectResponse:
        return RedirectResponse(PREFIX + path, status_code=303, headers=SECURITY_HEADERS)

    def saved(rule: Rule) -> str:
        # A typed conversation id can't be checked here: say how to check it.
        return "/?done=saved" if chosen_conversation(rule)[0] != SPECIFIC else "/?done=saved-specific"

    def page(handler: Handler, post: bool = False, asset: bool = False) -> Callable[[Request], Awaitable[Response]]:
        """`asset`: a stylesheet or icon, loaded by pages as a subresource; it holds nothing to protect."""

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
            except FormError as e:
                return error(str(e), 400, email)

        return endpoint

    def get_rule(request: Request) -> Rule:
        rid = request.path_params["rid"]
        rule = store.rule(rid) if RULE_ID.fullmatch(rid) else None
        if rule is None:
            raise FormError("This trigger doesn't exist (any more).")
        return rule

    # -- status ---------------------------------------------------------------
    def banners() -> list[dict[str, str]]:
        out = []
        now = store.now()
        status, detail = google.status()
        if status != Status.OK:
            level, title, text = GOOGLE_BANNERS[status]
            out.append({"level": level, "title": title, "text": f"{detail}. {text}" if detail else text})
        beat = store.heartbeat()
        if beat is None:
            out.append(
                {
                    "level": "bad",
                    "title": "Lettuce isn't picking up requests",
                    "text": "Lettuce hasn't checked for requests yet. Matches wait until it does. "
                    "If this stays, ask whoever runs your Lettuce to check the gmail-triggers setup.",
                }
            )
        elif now - beat.at > HEARTBEAT_STALE_SECONDS:
            out.append(
                {
                    "level": "bad",
                    "title": "Lettuce isn't picking up requests",
                    "text": f"Lettuce last checked for requests at {local_time(beat.at)}. Matches wait until it does.",
                }
            )
        elif not beat.letta_ok:
            out.append(
                {
                    "level": "warn",
                    "title": "Lettuce reported a problem",
                    "text": beat.error or "Lettuce could not run its command line tool.",
                }
            )
        failures = store.failures_since(now - 86400)
        if failures:
            plural = "s" if failures != 1 else ""
            out.append(
                {
                    "level": "warn",
                    "title": f"{failures} request{plural} failed in the last day",
                    "text": "Open a trigger's history to see what Lettuce reported.",
                }
            )
        for gap in store.gaps_since(now - 7 * 86400)[:3]:
            title, text = gap_text(gap)
            start, end = gap_times(gap)
            when = f"at {end}" if start == end else f"from {start} to {end}"
            out.append(
                {
                    "level": "warn",
                    "title": title,
                    "text": text,
                    "dismiss": str(gap["id"]),
                    "dismiss_label": f"Dismiss: {title}, {when}",
                }
            )
        return out

    # -- pages ----------------------------------------------------------------
    async def index(request: Request, email: str) -> Response:
        store.expire_claims(LOST_AFTER_SECONDS)
        return render(
            "triggers.html",
            email,
            rules=store.rules(),
            last_runs=store.last_runs(),
            pending=store.pending_counts(),
            banners=banners(),
            notice=NOTICES.get(request.query_params.get("done", "")),
            can_add=store.count_rules() < MAX_RULES,
            screen_on=store.screen_on(),
            held_count=len(store.held_for_review()),
            quarantined_count=len(store.quarantined()),
        )

    async def gmail_labels() -> tuple[list[Label] | None, str]:
        try:
            gmail = await google.connect()
            return await gmail.labels(), ""
        except GoogleUnavailable as e:
            status_title = GOOGLE_BANNERS.get(e.status, ("", "Gmail is unavailable", ""))[1]
            return None, status_title

    def example(request: Request) -> str | None:
        raw = request.query_params.get("example", "")
        if raw.isdigit() and 1 <= int(raw) <= len(EXAMPLES):
            return EXAMPLES[int(raw) - 1][1]
        return None

    async def form_page(
        email: str, rule: Rule, is_new: bool, problems: list[str] | None = None, senders_text: str | None = None
    ) -> Response:
        labels, labels_problem = await gmail_labels()
        # The picker should list agents made since the last list: ask for a new one.
        store.ask_for_agents()
        snapshot = store.agents()
        agents = list(snapshot or [])
        if rule.agent_id and rule.agent_id not in {a.id for a in agents}:
            agents.append(Agent(rule.agent_id, rule.agent_name or rule.agent_id))
        names = [a.name for a in agents]
        return render(
            "rule_form.html",
            email,
            status=400 if problems else 200,
            rule=rule,
            is_new=is_new,
            problems=problems or [],
            labels=label_choices(labels, rule),
            labels_problem=labels_problem,
            agents=[(a, names.count(a.name) > 1) for a in agents],
            agents_known=snapshot is not None,
            senders_text=senders_text if senders_text is not None else "\n".join(rule.senders),
            examples=EXAMPLES,
            max_per_hour_limit=MAX_MAX_PER_HOUR,
            max_per_run=MAX_LISTED_MESSAGES,
            new_senders_per_day=NEW_SENDERS_PER_DAY,
        )

    async def new_form(request: Request, email: str) -> Response:
        if store.count_rules() >= MAX_RULES:
            raise FormError(f"You have {MAX_RULES} triggers, the most there can be. Delete one first.")
        rule = Rule(name="", label_ids=["INBOX"], agent_id="", prompt=example(request) or "")
        return await form_page(email, rule, is_new=True)

    async def create(request: Request, email: str) -> Response:
        if store.count_rules() >= MAX_RULES:
            raise FormError(f"You have {MAX_RULES} triggers, the most there can be. Delete one first.")
        form = await request.form()
        labels, _ = await gmail_labels()
        rule, problems = parse_rule(form, None, labels, store.agents())
        if problems:
            return await form_page(email, rule, True, problems, str(form.get("senders", "")))
        store.save_rule(rule)
        return back(saved(rule))

    async def edit_form(request: Request, email: str) -> Response:
        rule = get_rule(request)
        text = example(request)
        return await form_page(email, replace(rule, prompt=text) if text else rule, is_new=False)

    async def update(request: Request, email: str) -> Response:
        current = get_rule(request)
        form = await request.form()
        labels, _ = await gmail_labels()
        rule, problems = parse_rule(form, current, labels, store.agents())
        if problems:
            return await form_page(email, rule, False, problems, str(form.get("senders", "")))
        store.save_rule(rule)
        return back(saved(rule))

    async def toggle(request: Request, email: str) -> Response:
        rule = get_rule(request)
        form = await request.form()
        store.set_enabled(rule.id, form.get("enabled") == "1")
        return back("/")

    async def delete(request: Request, email: str) -> Response:
        rule = get_rule(request)
        store.delete_rule(rule.id)
        return back("/?done=deleted")

    async def dismiss_gap(request: Request, email: str) -> Response:
        gid = request.path_params["gid"]
        if not (gid.isascii() and gid.isdigit() and len(gid) <= 18 and store.dismiss_gap(int(gid))):
            raise FormError("This notice doesn't exist (any more).")
        return back("/")

    async def history(request: Request, email: str) -> Response:
        rule = get_rule(request)
        store.expire_claims(LOST_AFTER_SECONDS)
        return render(
            "history.html",
            email,
            rule=rule,
            runs=store.runs(rule.id),
            held=len(store.pending(rule.id)),
            max_per_run=MAX_LISTED_MESSAGES,
            notice=NOTICES.get(request.query_params.get("done", "")),
        )

    async def test(request: Request, email: str) -> Response:
        rule = get_rule(request)
        send_test(store, rule, store.now())
        return back(f"/r/{rule.id}/history?done=test")

    # -- screening ------------------------------------------------------------
    def get_message_id(request: Request) -> str:
        mid = request.path_params["mid"]
        if not MESSAGE_ID.fullmatch(mid):
            raise FormError("This email isn't listed (any more).")
        return mid

    async def screening_page(
        request: Request, email: str, problem: str = "", trusted_text: str = "", status: int = 200
    ) -> Response:
        now = store.now()
        names = {r.id: r.name for r in store.rules()}
        state = await screen.status() if screen.available else None
        on = store.screen_on()
        warnings = []
        if not screen.available:
            warnings.append(("bad", "Screening isn't set up", SCREEN_UNSET))
        elif state is None:
            warnings.append(("warn", "The mail screen isn't answering", SCREEN_UNREACHABLE))
        elif not state.model_configured:
            warnings.append(("warn", "No model for the mail screen", SCREEN_NO_MODEL))
        if on and google.can_write() is False:
            warnings.append(("warn", "Screening can't change your Gmail", READ_ONLY))

        def rows(items: list[Flagged], spam: bool) -> list[dict[str, Any]]:
            return [
                {
                    "id": f.id,
                    "sender": f.sender,
                    "subject": f.subject,
                    "at": f.at,
                    "codes": shown_codes(f.verdict),
                    "rules": [names[r] for r in f.rule_ids if r in names],
                    "days_left": days_left(f.at, now) if spam else None,
                }
                for f in items
            ]

        return render(
            "screening.html",
            email,
            status=status,
            screen_on=on,
            spam_move=store.spam_move(),
            warnings=warnings,
            problem=problem,
            notice=NOTICES.get(request.query_params.get("done", "")),
            trusted=store.trusted(),
            trusted_text=trusted_text,
            max_trusted=MAX_TRUSTED_SENDERS,
            allowed_users=sorted(allowed_users),
            held=rows(store.held_for_review(), False),
            quarantined=rows(store.quarantined(), True),
            unscreened=store.unscreened_since(now - 86400),
            quarantine_label=QUARANTINE_LABEL,
        )

    async def screening(request: Request, email: str) -> Response:
        return await screening_page(request, email)

    async def switch(request: Request, email: str) -> Response:
        on = (await request.form()).get("on") == "1"
        if on:
            # Refused unless the screen says it has a model: turning it on with
            # none would only mark every mail unscreened.
            state = await screen.status() if screen.available else None
            problem = (
                SCREEN_UNSET
                if not screen.available
                else SCREEN_UNREACHABLE
                if state is None
                else ""
                if state.model_configured
                else SCREEN_NO_MODEL
            )
            if problem:
                return await screening_page(request, email, problem=problem, status=409)
        store.set_screen_on(on)
        log.info("screening switched on=%s", on)
        return back("/screening?done=" + ("screen-on" if on else "screen-off"))

    async def spam_move(request: Request, email: str) -> Response:
        on = (await request.form()).get("on") == "1"
        store.set_spam_move(on)
        log.info("spam move switched on=%s", on)
        return back("/screening?done=" + ("spam-on" if on else "spam-off"))

    async def add_trusted(request: Request, email: str) -> Response:
        text = str((await request.form()).get("addresses", ""))
        addresses, problem = parse_trusted(text)
        if not problem and not store.add_trusted(addresses):
            problem = f"List at most {MAX_TRUSTED_SENDERS} trusted senders: remove some first."
        if problem:
            return await screening_page(request, email, problem=problem, trusted_text=text[:4000], status=400)
        return back("/screening?done=trusted")

    async def remove_trusted(request: Request, email: str) -> Response:
        address = str((await request.form()).get("address", "")).lower()
        if not store.remove_trusted(address):
            raise FormError("That address isn't on the list (any more).")
        return back("/screening?done=trusted")

    async def release_held(request: Request, email: str) -> Response:
        mid = get_message_id(request)
        if not store.release_held(mid):
            raise FormError("This email isn't held (any more).")
        log.info("held mail released message=%s", mid)
        return back("/screening?done=released")

    async def dismiss_held(request: Request, email: str) -> Response:
        mid = get_message_id(request)
        if not store.dismiss_held(mid):
            raise FormError("This email isn't held (any more).")
        log.info("held mail dismissed message=%s", mid)
        return back("/screening?done=dismissed")

    async def release_quarantined(request: Request, email: str) -> Response:
        mid = get_message_id(request)
        if store.quarantine_entry(mid) is None:
            raise FormError("This email isn't in the Spam list (any more).")
        by_hand = f"You can move it back by hand in Gmail: search label:{QUARANTINE_LABEL} in:spam."
        try:
            gmail = await google.connect()
            done = await write(store, gmail, mid, "release")
        except (GoogleUnavailable, WriteFailed) as e:
            if isinstance(e, WriteFailed) and str(e) == "no write scope":
                reason = 'Gmail is read-only in Settings -> Google: raise it to "organize" to release from here.'
            else:
                reason = "Gmail didn't take it out of Spam. Try again later."
            return await screening_page(request, email, problem=f"{reason} {by_hand}", status=409)
        if not done:
            store.forget_quarantined(mid)
            return back("/screening?done=gone")
        store.released(mid)
        log.info("quarantined mail released message=%s", mid)
        return back("/screening?done=released-spam")

    # -- static: behind Access too (fetched with the Access cookie) -----------
    def static(body: bytes, media_type: str) -> Handler:
        async def serve(request: Request, email: str) -> Response:
            return Response(body, media_type=media_type, headers={**SECURITY_HEADERS, "cache-control": "no-cache"})

        return serve

    def icon(size: int) -> Handler:
        async def serve(request: Request, email: str) -> Response:
            return Response(
                icons.png(size), media_type="image/png", headers={**SECURITY_HEADERS, "cache-control": "max-age=86400"}
            )

        return serve

    async def healthz(request: Request) -> Response:
        return PlainTextResponse("ok")

    async def root(request: Request) -> Response:
        return RedirectResponse(PREFIX + "/", status_code=308)

    ui = [
        Route("/", page(index)),
        Route("/new", page(new_form)),
        Route("/rules", page(create, post=True), methods=["POST"]),
        Route("/r/{rid}", page(edit_form)),
        Route("/r/{rid}", page(update, post=True), methods=["POST"]),
        Route("/r/{rid}/toggle", page(toggle, post=True), methods=["POST"]),
        Route("/r/{rid}/delete", page(delete, post=True), methods=["POST"]),
        Route("/r/{rid}/history", page(history)),
        Route("/r/{rid}/test", page(test, post=True), methods=["POST"]),
        Route("/gaps/{gid}/dismiss", page(dismiss_gap, post=True), methods=["POST"]),
        Route("/screening", page(screening)),
        Route("/screening/switch", page(switch, post=True), methods=["POST"]),
        Route("/screening/spam-move", page(spam_move, post=True), methods=["POST"]),
        Route("/screening/trusted", page(add_trusted, post=True), methods=["POST"]),
        Route("/screening/trusted/remove", page(remove_trusted, post=True), methods=["POST"]),
        Route("/screening/held/{mid}/release", page(release_held, post=True), methods=["POST"]),
        Route("/screening/held/{mid}/dismiss", page(dismiss_held, post=True), methods=["POST"]),
        Route("/screening/spam/{mid}/release", page(release_quarantined, post=True), methods=["POST"]),
        Route("/lollo.css", page(static(lollo_css, "text/css"), asset=True)),
        Route("/app.css", page(static(app_css, "text/css"), asset=True)),
        Route("/icon-192.png", page(icon(192), asset=True)),
        Route("/icon-512.png", page(icon(512), asset=True)),
    ]

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        if poller is None:
            yield
            return
        async with anyio.create_task_group() as tg:
            tg.start_soon(poller.run)
            try:
                yield
            finally:
                tg.cancel_scope.cancel()

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            *executor_routes(store, executor_token),
            Route(PREFIX, root),
            Mount(PREFIX, routes=ui),
        ],
        lifespan=lifespan,
        # Bodies are capped before anything reads them (lollo_common.limits).
        middleware=[Middleware(BodyLimit)],
    )
