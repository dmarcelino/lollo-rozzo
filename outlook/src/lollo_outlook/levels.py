"""The permission policy: which Outlook services agents may use, and how far.

Modelled on Lettuce's Google Workspace levels (bff/src/google/policy.ts): one level
per service, cumulative and lowest-first, `None` for off. The person sets them on
the Outlook page; the sidecar lists and executes only the tools a level permits, so
the policy holds where no agent shell can reach it.

Three differences from Google's model:
  * Mail puts `drafts` before `organize` (Gmail goes readonly, organize, drafts):
    a draft stays in plain sight in Drafts, while `organize` can move mail where
    the person won't see it. Keep this order when lining Outlook up with Gmail.
  * Calendar has a `self-events` level between `readonly` and `full`: create, update
    and delete events on the person's own calendar with **no attendees**. Attendees
    (which mail an invitation) need `full`. `calendar_allows_attendees` is the gate.
  * Shared mailboxes are not a level but a list of addresses, always read-only
    (`shared_mailboxes`); the mail read tools accept one only if it is listed.

Allowed recipients live alongside the levels (recipients.py). So do SharePoint's
address and the sites agents may read (openspec sharepoint-read-only, D7): SharePoint
has the one level `readonly`, and is off without an address. A site is
`/sites/<name>` or `/teams/<name>`, a person's OneDrive `/personal/<name>`, compared
whole and without regard to case.

Teams has two levels: `readonly`, set by connecting it (openspec teams-read-only, D4), and
`self-messages`, which adds writing to the person in their own chat with themselves (openspec
teams-self-messages, D2). They count only for the account it was connected for. Two lists of chat ids go with
it, compared without regard to case: the chats the person keeps private, and those with
people from outside the organization that they let agents read. A chat is never on both.

Planner (openspec planner-access, D2, D5) has five levels, each a risk the person can see:
other people's plans, then the person's own tasks, then other people's, then tasks gone for
good. They count only while Planner is connected and only for the account they were set for.
Two lists go with them, and both allow nothing when they are empty: the plans agents may
write in, by id, and the people they may assign tasks to. Mail's own list is the other way
round.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from urllib.parse import parse_qs, urlsplit

from lollo_common.text import one_line

from .recipients import InvalidRecipientEntry, normalize_entries, validate_entries

# Services and their ordered levels. A tool names the service and the lowest level
# that may run it (TOOL_REQUIREMENTS, mcp_tools.py).
LEVELS: dict[str, tuple[str, ...]] = {
    "mail": ("readonly", "drafts", "organize", "send", "full"),
    "calendar": ("readonly", "self-events", "full"),
    "tasks": ("readonly", "manage"),
    "sharepoint": ("readonly",),
    "teams": ("readonly", "self-messages"),
    "planner": ("readonly", "create", "edit", "manage", "full"),
}
SERVICES: tuple[str, ...] = tuple(LEVELS)
SHAREPOINT = "sharepoint"
TEAMS = "teams"
PLANNER = "planner"

# At most this many sites: the list goes into the address of a search.
MAX_SITES = 50
MAX_SITE_NAME = 128
SHAREPOINT_FORM = "Give your SharePoint address as example.sharepoint.com, with nothing before or after it."
SITE_FORM = "Give a site as /sites/name or /teams/name, or a person's OneDrive as /personal/name"
_TENANT = re.compile(r"([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\.sharepoint\.com")
# What no site's name holds, and what would mean something else in an address or a
# search: a quote above all, which would end a search's list of sites.
_SITE = re.compile(r"/(sites|teams|personal)/([^/\\\"%*?#|:\x00-\x1f\x7f-\x9f]+)", re.IGNORECASE)

MAX_PRIVATE_CHATS = 500
MAX_OUTSIDE_CHATS = 500
# A chat's id: one to one, a group or a meeting, and a group's older form. A channel's
# (@thread.tacv2), a feed's (48:...) and one with anything after it are none.
_CHAT = re.compile(r"19:[A-Za-z0-9_=-]{1,200}@(?:unq\.gbl\.spaces|thread\.v2|thread\.skype)")

MAX_PLANS = 50
# The id of a plan, a bucket or a task: 28 characters, and their case counts.
_PLANNER_ID = re.compile(r"[A-Za-z0-9_-]{28}")
# Where Planner's own links to a plan are, and what comes before its id in their path.
PLANNER_HOSTS = ("planner.cloud.microsoft", "tasks.office.com")
_BEFORE_PLAN = ("plan", "planviews")


def is_level(service: str, value: object) -> bool:
    return isinstance(value, str) and value in LEVELS.get(service, ())


def level_rank(service: str, level: str | None) -> int:
    """Position of a level in its service's order; -1 for off/unknown."""
    if level is None:
        return -1
    try:
        return LEVELS[service].index(level)
    except (KeyError, ValueError):
        return -1


class InvalidPolicy(ValueError):
    """A save-time policy value that is not a known service, level or entry."""


@dataclass(frozen=True)
class Policy:
    """What agents may do with the connected mailbox. `levels[service]` is the level
    or None (off); `allowed_recipients` an address/`@domain` list (empty: no
    restriction); `shared_mailboxes` the read-only shared addresses."""

    levels: dict[str, str | None] = field(default_factory=dict)
    allowed_recipients: tuple[str, ...] = ()
    shared_mailboxes: tuple[str, ...] = ()
    # SharePoint: the tenant's address, or "", and the sites agents may read.
    sharepoint_address: str = ""
    sharepoint_sites: tuple[str, ...] = ()
    # Teams: whether the person connected it, for which account (its oid and tid), the chats
    # of that account they keep private, and those with people from outside they allow.
    teams_on: bool = False
    teams_account: tuple[str, str] | None = None
    teams_private: tuple[str, ...] = ()
    teams_outside: tuple[str, ...] = ()
    # Planner: whether the person connected it, for which account, the plans of that account
    # agents may write in and who they may assign tasks to. Empty lists allow nothing.
    planner_on: bool = False
    planner_account: tuple[str, str] | None = None
    planner_plans: tuple[str, ...] = ()
    planner_assignees: tuple[str, ...] = ()

    def level(self, service: str) -> str | None:
        return self.levels.get(service)

    def permits(self, service: str, needed: str) -> bool:
        """True when the service's level is at least `needed`."""
        have = level_rank(service, self.level(service))
        want = level_rank(service, needed)
        return want >= 0 and have >= want

    @property
    def calendar_allows_attendees(self) -> bool:
        """Only `calendar: full` may create or notify attendees; `self-events` is
        own-calendar, no-invite."""
        return self.permits("calendar", "full")

    @property
    def sharepoint_hosts(self) -> tuple[str, ...]:
        """The tenant's SharePoint and OneDrive hosts; none while SharePoint is off."""
        if not self.sharepoint_address or not self.permits(SHAREPOINT, "readonly"):
            return ()
        return self.sharepoint_address, onedrive_host(self.sharepoint_address)

    def lists_site(self, path: str) -> bool:
        """Whether a server-relative path is on a listed site, or below one."""
        site = site_of(path)
        return bool(site) and site.lower() in {listed.lower() for listed in self.sharepoint_sites}

    def teams_allowed(self, oid: str, tid: str) -> bool:
        """Whether agents may read chats of this account: the one Teams was connected for."""
        return self.teams_on and self.permits(TEAMS, "readonly") and self.teams_account == (oid, tid)

    def teams_writes(self, oid: str, tid: str) -> bool:
        """Whether agents may write to the person, in the person's own chat."""
        return self.teams_allowed(oid, tid) and self.permits(TEAMS, "self-messages")

    def keeps_private(self, chat: str) -> bool:
        return chat.lower() in {kept.lower() for kept in self.teams_private}

    def allows_outside(self, chat: str) -> bool:
        """Whether agents may read this chat although people from outside are in it, or may be."""
        return chat.lower() in {allowed.lower() for allowed in self.teams_outside} and not self.keeps_private(chat)

    def planner_permits(self, oid: str, tid: str, needed: str) -> bool:
        """Whether Planner's level is at least `needed`, for this account."""
        return self.planner_on and self.permits(PLANNER, needed) and self.planner_account == (oid, tid)

    def lists_plan(self, plan: str) -> bool:
        """Whether the person lets agents write in this plan."""
        return plan in self.planner_plans

    def allows_shared(self, mailbox: str) -> bool:
        value = mailbox.strip().lower()
        return value in self.shared_mailboxes


def onedrive_host(address: str) -> str:
    return address.removesuffix(".sharepoint.com") + "-my.sharepoint.com"


def sharepoint_address(value: object) -> str:
    """A tenant's SharePoint address, lowercase, or "" for anything else: its OneDrive or
    admin host, a longer name that only holds it, a path."""
    text = value.strip().lower() if isinstance(value, str) else ""
    found = _TENANT.fullmatch(text)
    return text if found and not found[1].endswith(("-my", "-admin")) else ""


def site_entry(value: object) -> str:
    """One site or OneDrive as the list keeps it, or "" for anything else."""
    text = value.strip() if isinstance(value, str) else ""
    found = _SITE.fullmatch(text)
    if not found or len(found[2]) > MAX_SITE_NAME or found[2] in (".", "..") or found[2] != one_line(found[2], MAX_SITE_NAME):
        return ""
    return f"/{found[1].lower()}/{found[2]}"


def site_of(path: str) -> str:
    """The site a server-relative path is on: its first two segments, or ""."""
    segments = path.split("/")
    if len(segments) < 3 or segments[0] or segments[1].lower() not in ("sites", "teams", "personal") or not segments[2]:
        return ""
    return f"/{segments[1].lower()}/{segments[2]}"


def is_chat_id(value: object) -> bool:
    """Whether this has the form of a chat's id, and so is one segment of a path."""
    return isinstance(value, str) and _CHAT.fullmatch(value) is not None


def is_planner_id(value: object) -> bool:
    """Whether this has the form of a plan's, a bucket's or a task's id, and so is one
    segment of a path."""
    return isinstance(value, str) and _PLANNER_ID.fullmatch(value) is not None


def plan_of_link(value: object) -> str:
    """The plan a link from Planner's address bar opens, or "" for any other link. The link
    itself is never opened."""
    text = value.strip() if isinstance(value, str) else ""
    try:
        parts = urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if parts.scheme != "https" or host not in PLANNER_HOSTS or port or parts.username is not None:
        return ""
    segments = parts.path.split("/")
    for before, plan in zip(segments, segments[1:], strict=False):
        if before.lower() in _BEFORE_PLAN and is_planner_id(plan):
            return plan
    # An older form has it in the address's query, or in one after the "#".
    for query in (parts.query, urlsplit(parts.fragment).query):
        named = [plan for name, plans in parse_qs(query).items() if name.lower() == "planid" for plan in plans]
        if len(named) == 1 and is_planner_id(named[0]):
            return named[0]
    return ""


def _plans_of(value: object) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for item in value if is_planner_id(item))) if isinstance(value, list) else ()


def _chats_of(value: object) -> tuple[str, ...]:
    out: dict[str, str] = {}
    for item in value if isinstance(value, list) else []:
        if is_chat_id(item):
            out.setdefault(item.lower(), item)
    return tuple(out.values())


def _account_of(value: object) -> tuple[str, str] | None:
    if isinstance(value, list) and len(value) == 2 and all(isinstance(part, str) and part for part in value):
        return value[0], value[1]
    return None


def _sites_of(value: object) -> tuple[str, ...]:
    out: dict[str, str] = {}
    for item in value if isinstance(value, list) else []:
        if entry := site_entry(item):
            out.setdefault(entry.lower(), entry)
    return tuple(out.values())[:MAX_SITES]


def _levels_of(value: object) -> dict[str, str | None]:
    raw = value if isinstance(value, dict) else {}
    return {service: (raw.get(service) if is_level(service, raw.get(service)) else None) for service in SERVICES}


def _mailboxes_of(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and "@" in item:
            address = item.strip().lower()
            if address and address not in out:
                out.append(address)
    return tuple(out)


def parse_policy(value: object) -> Policy:
    """Read a stored policy leniently: anything unrecognised loads as off/empty,
    never as more access (as Lettuce's settings parser does)."""
    raw = value if isinstance(value, dict) else {}
    levels, address = _levels_of(raw.get("levels")), sharepoint_address(raw.get("sharepointAddress"))
    if not address:
        levels[SHAREPOINT] = None
    account = _account_of(raw.get("teamsAccount"))
    teams_on = raw.get("teamsOn") is True and account is not None
    if not teams_on:
        levels[TEAMS] = None
    planner_account = _account_of(raw.get("plannerAccount"))
    planner_on = raw.get("plannerOn") is True and planner_account is not None
    if not planner_on:
        levels[PLANNER] = None
    assignees = raw.get("plannerAssignees")
    private = _chats_of(raw.get("teamsPrivate")) if account else ()
    return Policy(
        levels=levels,
        allowed_recipients=tuple(normalize_entries(raw.get("allowedRecipients") or [])),
        shared_mailboxes=_mailboxes_of(raw.get("sharedMailboxes")),
        sharepoint_address=address,
        sharepoint_sites=_sites_of(raw.get("sharepointSites")),
        teams_on=teams_on,
        teams_account=account,
        teams_private=private[:MAX_PRIVATE_CHATS],
        teams_outside=_without(_chats_of(raw.get("teamsOutside")), private)[:MAX_OUTSIDE_CHATS] if account else (),
        planner_on=planner_on,
        planner_account=planner_account,
        planner_plans=_plans_of(raw.get("plannerPlans"))[:MAX_PLANS] if planner_account else (),
        planner_assignees=tuple(normalize_entries(assignees)) if planner_account and isinstance(assignees, list) else (),
    )


def policy_to_json(policy: Policy) -> dict[str, object]:
    return {
        "levels": {service: policy.level(service) for service in SERVICES},
        "allowedRecipients": list(policy.allowed_recipients),
        "sharedMailboxes": list(policy.shared_mailboxes),
        "sharepointAddress": policy.sharepoint_address,
        "sharepointSites": list(policy.sharepoint_sites),
        "teamsOn": policy.teams_on,
        "teamsAccount": list(policy.teams_account) if policy.teams_account else None,
        "teamsPrivate": list(policy.teams_private),
        "teamsOutside": list(policy.teams_outside),
        "plannerOn": policy.planner_on,
        "plannerAccount": list(policy.planner_account) if policy.planner_account else None,
        "plannerPlans": list(policy.planner_plans),
        "plannerAssignees": list(policy.planner_assignees),
    }


def apply_update(current: Policy, body: object) -> Policy:
    """Apply a browser update, validating strictly. Absent keys keep their value;
    an unknown service, level or malformed entry is refused by name."""
    if not isinstance(body, dict):
        raise InvalidPolicy("Expected a JSON object")
    next_levels = dict(current.levels)
    next_recipients = current.allowed_recipients
    next_mailboxes = current.shared_mailboxes

    if "levels" in body:
        raw = body["levels"]
        if not isinstance(raw, dict):
            raise InvalidPolicy("levels must be an object")
        for key in raw:
            if key not in SERVICES:
                raise InvalidPolicy(f"Unknown service: {key}")
        for service in SERVICES:
            if service not in raw:
                continue
            level = raw[service]
            if level is None or level == "":
                next_levels[service] = None
            elif is_level(service, level):
                next_levels[service] = level
            else:
                raise InvalidPolicy(f"Unknown {service} level: {level}")

    if "allowedRecipients" in body:
        raw = body["allowedRecipients"]
        if not isinstance(raw, list) or not all(isinstance(entry, str) for entry in raw):
            raise InvalidPolicy("allowedRecipients must be a list of text")
        try:
            next_recipients = tuple(validate_entries(raw))
        except InvalidRecipientEntry as error:
            raise InvalidPolicy(str(error)) from error

    if "sharedMailboxes" in body:
        raw = body["sharedMailboxes"]
        if not isinstance(raw, list) or not all(isinstance(entry, str) for entry in raw):
            raise InvalidPolicy("sharedMailboxes must be a list of text")
        invalid = [entry for entry in raw if entry.strip() and "@" not in entry]
        if invalid:
            raise InvalidPolicy("Not a mailbox address: " + ", ".join(invalid))
        next_mailboxes = _mailboxes_of(raw)

    address, sites = _sharepoint_update(current, body)
    if next_levels.get(SHAREPOINT) and not address:
        raise InvalidPolicy(f"SharePoint needs your address. {SHAREPOINT_FORM}")
    teams = _teams_update(current, body)
    if next_levels.get(TEAMS) and not teams[0]:
        raise InvalidPolicy("Connect Teams first.")
    planner = _planner_update(current, body)
    if next_levels.get(PLANNER) and not planner[0]:
        raise InvalidPolicy("Connect Planner first.")

    return replace(
        current,
        levels=next_levels,
        allowed_recipients=next_recipients,
        shared_mailboxes=next_mailboxes,
        sharepoint_address=address,
        sharepoint_sites=sites,
        teams_on=teams[0],
        teams_account=teams[1],
        teams_private=teams[2],
        teams_outside=teams[3],
        planner_on=planner[0],
        planner_account=planner[1],
        planner_plans=planner[2],
        planner_assignees=planner[3],
    )


def _planner_update(
    current: Policy, body: dict[object, object]
) -> tuple[bool, tuple[str, str] | None, tuple[str, ...], tuple[str, ...]]:
    """Whether Planner is on, for which account, and its two lists after an update. Another
    account has neither of the earlier one's."""
    on, account = current.planner_on, current.planner_account
    plans, assignees = current.planner_plans, current.planner_assignees
    if "plannerAccount" in body:
        account = _account_of(body["plannerAccount"])
        if account is None:
            raise InvalidPolicy("plannerAccount must be an account and its tenant")
        if account != current.planner_account:
            plans, assignees = (), ()
    if "plannerOn" in body:
        if not isinstance(body["plannerOn"], bool):
            raise InvalidPolicy("plannerOn must be true or false")
        on = body["plannerOn"]
    if on and account is None:
        raise InvalidPolicy("Sign in to Outlook first.")
    if "plannerPlans" in body:
        raw = body["plannerPlans"]
        if not isinstance(raw, list) or not all(is_planner_id(plan) for plan in raw):
            raise InvalidPolicy("plannerPlans must be a list of plan ids")
        plans = _plans_of(raw)
        if len(plans) > MAX_PLANS:
            raise InvalidPolicy(f"At most {MAX_PLANS} plans can be listed.")
    if "plannerAssignees" in body:
        raw = body["plannerAssignees"]
        if not isinstance(raw, list) or not all(isinstance(entry, str) for entry in raw):
            raise InvalidPolicy("plannerAssignees must be a list of text")
        try:
            assignees = tuple(validate_entries(raw))
        except InvalidRecipientEntry as error:
            raise InvalidPolicy(str(error)) from error
    return on, account, plans, assignees


def _teams_update(
    current: Policy, body: dict[object, object]
) -> tuple[bool, tuple[str, str] | None, tuple[str, ...], tuple[str, ...]]:
    """Whether Teams is on, for which account, its private chats and the allowed ones with
    people from outside after an update. Another account has none of the earlier one's."""
    on, account = current.teams_on, current.teams_account
    private, outside = current.teams_private, current.teams_outside
    if "teamsAccount" in body:
        account = _account_of(body["teamsAccount"])
        if account is None:
            raise InvalidPolicy("teamsAccount must be an account and its tenant")
        if account != current.teams_account:
            private, outside = (), ()
    if "teamsOn" in body:
        if not isinstance(body["teamsOn"], bool):
            raise InvalidPolicy("teamsOn must be true or false")
        on = body["teamsOn"]
    if on and account is None:
        raise InvalidPolicy("Sign in to Outlook first.")
    if "teamsPrivate" in body:
        raw = body["teamsPrivate"]
        if not isinstance(raw, list) or not all(is_chat_id(chat) for chat in raw):
            raise InvalidPolicy("teamsPrivate must be a list of chat ids")
        private = _chats_of(raw)
        if len(private) > MAX_PRIVATE_CHATS:
            raise InvalidPolicy(f"At most {MAX_PRIVATE_CHATS} chats can be marked private.")
    if "teamsOutside" in body:
        raw = body["teamsOutside"]
        if not isinstance(raw, list) or not all(is_chat_id(chat) for chat in raw):
            raise InvalidPolicy("teamsOutside must be a list of chat ids")
        outside = _chats_of(raw)
        if len(outside) > MAX_OUTSIDE_CHATS:
            raise InvalidPolicy(f"At most {MAX_OUTSIDE_CHATS} chats with people from outside can be allowed.")
    return on, account, private, _without(outside, private)


def _without(chats: tuple[str, ...], private: tuple[str, ...]) -> tuple[str, ...]:
    """The chats but the private ones: private wins over allowed."""
    kept = {chat.lower() for chat in private}
    return tuple(chat for chat in chats if chat.lower() not in kept)


def _sharepoint_update(current: Policy, body: dict[object, object]) -> tuple[str, tuple[str, ...]]:
    """The address and the sites after an update. Another address drops the earlier
    one's sites, also where the update repeats them, unless it says that its sites are
    the new address's (`sharepointSitesFor`: the page took the earlier ones out)."""
    address, sites = current.sharepoint_address, current.sharepoint_sites
    if "sharepointAddress" in body:
        raw = body["sharepointAddress"]
        if not isinstance(raw, str):
            raise InvalidPolicy("sharepointAddress must be text")
        address = sharepoint_address(raw)
        if raw.strip() and not address:
            raise InvalidPolicy(f"That is not a SharePoint address. {SHAREPOINT_FORM}")
    if "sharepointSites" in body:
        raw = body["sharepointSites"]
        if not isinstance(raw, list) or not all(isinstance(entry, str) for entry in raw):
            raise InvalidPolicy("sharepointSites must be a list of text")
        invalid = [one_line(entry, 80) for entry in raw if entry.strip() and not site_entry(entry)]
        if invalid:
            raise InvalidPolicy(f"{SITE_FORM}, not as: " + ", ".join(invalid))
        if len({site_entry(entry).lower() for entry in raw if entry.strip()}) > MAX_SITES:
            raise InvalidPolicy(f"At most {MAX_SITES} sites can be listed.")
        sites = _sites_of(raw)
    if address != current.sharepoint_address and body.get("sharepointSitesFor") != address:
        before = {site.lower() for site in current.sharepoint_sites}
        sites = tuple(site for site in sites if site.lower() not in before)
    return address, sites


def serving(policy: Policy) -> bool:
    """Whether any service is on at all."""
    return any(policy.level(service) is not None for service in SERVICES)


def enabled_services(policy: Policy) -> Iterable[str]:
    return (service for service in SERVICES if policy.level(service) is not None)
