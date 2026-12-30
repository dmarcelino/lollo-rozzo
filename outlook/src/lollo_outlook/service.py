"""The façade the app and the MCP tools share: the connected session, the stored
policy, and the Outlook client. Policy is enforced in mcp_tools.py, which holds the
per-tool level and recipient rules; this module holds state and persists it."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
from collections import OrderedDict
from typing import Any

from lollo_common.screenclient import ScreenClient

from .config import GRAPH_CALLS_AT_ONCE, PREFIX, SIGNIN_HOST, Settings
from .gate import Gate
from .graph_session import EXPIRY_WINDOW_SECONDS, GraphAccess, GraphSession
from .guard import SigninNetwork
from .levels import (
    PLANNER,
    SHAREPOINT,
    TEAMS,
    InvalidPolicy,
    Policy,
    apply_update,
    is_level,
    parse_policy,
    policy_to_json,
    serving,
    site_entry,
)
from .outlook_client import OutlookClient
from .paging import PageStore
from .planner_client import PlannerClient
from .planner_reader import PlannerNames
from .planner_writer import PlannerWriter
from .recipients import AllowedRecipients
from .screenstore import ScreenStore
from .sharepoint_client import SharepointClient
from .sharepoint_session import SharepointSession
from .signin import AGAIN, SHAREPOINT_AGAIN, Signin
from .signinhosts import SigninHosts
from .signinproxy import SigninProxy
from .teams_client import TeamsClient
from .teams_pace import TeamsPace
from .teams_rules import ChatRules
from .teams_search import TeamsSearch
from .teams_writer import TeamsWriter
from .tokens import Session, SessionStore

log = logging.getLogger("lollo_outlook.service")

# How the last sign-in ended, as the page says it. Another outcome is the sign-in's
# own message (signin.py), shown as it is.
OUTCOMES = {
    "": "",
    "connected": "",
    "cancelled": "",
    "timeout": "The sign-in ended after 10 minutes without reaching Outlook. Sign in again to try once more.",
}


# Sites agents asked for that aren't listed, shown on the page.
MAX_REFUSED_SITES = 20


def _ticked(listed: tuple[str, ...], shown: list[str], ticked: list[str]) -> list[str]:
    """A list of chats after the person saved the page: of those shown, the ticked ones, and
    the others as they were."""
    seen, marked = {chat.lower() for chat in shown}, {chat.lower(): chat for chat in ticked}
    kept = [chat for chat in listed if chat.lower() not in seen]
    return [*kept, *(chat for key, chat in marked.items() if key in seen)]


class Service:
    def __init__(
        self,
        settings: Settings,
        http: Any | None = None,
        screen: ScreenClient | None = None,
        sharepoint_http: Any | None = None,
        teams_http: Any | None = None,
        planner_http: Any | None = None,
        teams_pace: TeamsPace | None = None,
    ):
        self._settings = settings
        self.store = SessionStore(settings)
        self.client = OutlookClient(settings, self.store, http)
        # The next pages of mail lists and searches, by the cursor an agent has.
        self.pages = PageStore()
        self._policy = self._load_policy()
        self.screen = screen or ScreenClient(settings.screen_url, settings.screen_token)
        self.screening = ScreenStore(settings.screening_path)
        self.gate = Gate(
            self.client,
            self.screen,
            self.screening,
            lambda: self.store.account,
            settings.allowed_users,
            f"{settings.public_origin}{PREFIX}/#withheld",
        )
        if self.store.account:
            self.gate.use_account(self.store.account)
        # The sign-in browser: its network, its proxy, the hosts it may reach, and
        # the sign-in and renewal that drive it.
        explicit = ipaddress.ip_network(settings.signin_network, strict=False) if settings.signin_network else None
        self.signin_network = SigninNetwork(explicit, SIGNIN_HOST)
        self.hosts = SigninHosts(settings.hosts_path)
        self.proxy = SigninProxy(self.signin_network, self.hosts)
        self.signin = Signin(settings.signin_url, settings.signin_secret, self.store, self.hosts, self.connect)
        # SharePoint, with a session, a client and cursors of its own, so that nothing
        # that goes wrong there reaches mail.
        self.sharepoint = SharepointSession(settings, self.store, self._policy.sharepoint_hosts)
        self.sharepoint_client = SharepointClient(
            self.store, self.sharepoint, sharepoint_http, lambda: self._policy.sharepoint_sites
        )
        self.sharepoint.use_whoami(self.sharepoint_client.whoami)
        self.sharepoint_pages = PageStore()
        self._refused_sites: OrderedDict[str, str] = OrderedDict()
        self.hosts.use_sharepoint(self._policy.sharepoint_hosts)
        # The token for Microsoft Graph, one for Teams and Planner, and each one's side of it.
        connected = {TEAMS: self._policy.teams_on, PLANNER: self._policy.planner_on}
        self.graph_turn = asyncio.Semaphore(GRAPH_CALLS_AT_ONCE)
        self.graph = GraphSession(settings, self.store, [name for name, on in connected.items() if on])
        self.teams, self.planner = self.graph.teams, self.graph.planner
        self.hosts.use_graph(any(connected.values()))
        # Teams, apart in the same way: its pace, its client for Graph, the one search, what writes to the
        # person, the rules for which chats, and cursors.
        self.teams_pace = teams_pace or TeamsPace()
        self.teams_client = TeamsClient(self.store, self.teams, self.teams_pace, teams_http)
        self.teams_search = TeamsSearch(self.store, self.teams_pace, teams_http)
        self.teams_writer = TeamsWriter(self.teams_client, self.store, self.teams, self.teams_pace, teams_http)
        self.teams_rules = ChatRules(self.teams_client, self.store, lambda: self._policy)
        self.teams_pages = PageStore()
        # Planner, apart too: its client and what writes, what plans and people are called, and cursors.
        self.planner_client = PlannerClient(self.store, self.planner, planner_http)
        self.planner_writer = PlannerWriter(self.planner_client, self.store, self.planner, planner_http)
        self.planner_names = PlannerNames(self.planner_client)
        self.planner_pages = PageStore()
        self.use_signin(self.signin)

    def use_signin(self, signin: Signin) -> None:
        """What drives the sign-in browser, for every service."""
        self.signin = signin
        self.client.use_renewer(signin.renew)
        signin.use_sharepoint(self.sharepoint)
        self.sharepoint_client.use_renewer(signin.renew_sharepoint, signin.asks_person)
        signin.use_graph(self.graph)
        self.teams_client.use_renewer(signin.renew_teams)
        self.planner_client.use_renewer(signin.renew_planner)
        self.teams_search.use_renewer(signin.renew)

    async def start(self) -> None:
        """What runs beside the app: the sign-in browser's proxy."""
        await self.proxy.start(port=self._settings.proxy_port)

    # -- policy -----------------------------------------------------------

    def _load_policy(self) -> Policy:
        try:
            with open(self._settings.policy_path, encoding="utf-8") as handle:
                return parse_policy(json.load(handle))
        except FileNotFoundError:
            return Policy()
        except (OSError, ValueError) as error:
            log.warning("policy file unreadable (%s); starting with none", type(error).__name__)
            return Policy()

    def _save_policy(self, policy: Policy) -> None:
        tmp = f"{self._settings.policy_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(policy_to_json(policy), handle, indent=2)
        os.replace(tmp, self._settings.policy_path)

    @property
    def policy(self) -> Policy:
        return self._policy

    def update_policy(self, body: Any) -> Policy:
        self._policy = apply_update(self._policy, body)
        self._save_policy(self._policy)
        self.sharepoint_pages.clear()
        self.teams_pages.clear()
        self.planner_pages.clear()
        # Other hosts than before, or none, end the session here and now: a run that is
        # still opening one finds nothing to store it for.
        self.hosts.use_sharepoint(self._policy.sharepoint_hosts)
        self.sharepoint.use_hosts(self._policy.sharepoint_hosts)
        return self._policy

    async def update_sharepoint(self, on: bool, address: str, sites: list[str], sites_for: str = "") -> Policy:
        """SharePoint's own settings. Turning it off or another address deletes its
        session and ends what opens it; turning it on tries the kept sign-in first.
        `sites_for` is the address the sites are known to be on."""
        before = self._policy.sharepoint_hosts
        levels = {SHAREPOINT: "readonly" if on else None}
        body = {"levels": levels, "sharepointAddress": address, "sharepointSites": sites, "sharepointSitesFor": sites_for}
        policy = self.update_policy(body)
        if policy.sharepoint_hosts != before:
            self._refused_sites.clear()
            await self.signin.stop_sharepoint()
            self.signin.connect_sharepoint()
        return policy

    def add_site(self, site: str) -> Policy:
        """Add one site to the list: one an agent asked for."""
        return self.update_policy({"sharepointSites": [*self._policy.sharepoint_sites, site]})

    def note_refused_site(self, site: str) -> None:
        """An agent asked for a site that isn't listed. Anyone who mails a link can make
        one appear, so the page only offers it."""
        if entry := site_entry(site):
            self._refused_sites[entry.lower()] = entry
            self._refused_sites.move_to_end(entry.lower())
            while len(self._refused_sites) > MAX_REFUSED_SITES:
                self._refused_sites.popitem(last=False)

    def refused_sites(self) -> list[str]:
        return [site for site in reversed(self._refused_sites.values()) if not self._policy.lists_site(site)]

    # -- Teams --------------------------------------------------------------

    async def connect_teams(self) -> None:
        """The person connects Teams, which lets agents read, or tries again. Trying again
        lets nobody in: Teams connected by an earlier build stays closed until it is turned
        off and on, since its page promised that connecting let no agent read."""
        session = self.store.session
        if session is None:
            raise InvalidPolicy("Sign in to Outlook first.")
        if not self._policy.teams_on:
            account = [session.oid, session.tid]
            self.update_policy({"teamsOn": True, "teamsAccount": account, "levels": {TEAMS: "readonly"}})
            self._use_teams()
        if self.teams.works:  # with the token Planner uses
            self.signin.graph_works(TEAMS)
        else:
            self.signin.connect_teams()

    async def turn_off_teams(self) -> None:
        """Ends what opens Teams, and deletes the token unless Planner uses it. Both lists
        of chats stay as they are."""
        self.update_policy({"teamsOn": False, "levels": {TEAMS: None}})
        self._use_teams()
        await self.signin.stop_teams()

    def teams_connect_id(self) -> str:
        return self._account_mark("teams-connect")

    def teams_chats_id(self) -> str:
        """Names both lists too: a page left open from before a change would put back a
        permission the person took away."""
        policy = self._policy
        return self._account_mark("\0".join(["teams-chats", *policy.teams_private, "", *policy.teams_outside]))

    def teams_level_id(self) -> str:
        """Names the level too: a page left open from before a change would undo it."""
        return self._account_mark(f"teams-level\0{self._policy.level(TEAMS) or ''}")

    def set_teams_level(self, level: str) -> None:
        """How far agents may go in Teams, once connecting it let them read."""
        session = self.store.session
        if session is None or not self._policy.teams_allowed(session.oid, session.tid):
            raise InvalidPolicy("Connect Teams first.")
        if not is_level(TEAMS, level):
            raise InvalidPolicy("Choose one of the levels.")
        self.update_policy({"levels": {TEAMS: level}})

    def _account_mark(self, form: str) -> str:
        """Names the connected account to a form of the page, without giving its id."""
        session = self.store.session
        return hashlib.sha256(f"{form}\0{session.oid}\0{session.tid}".encode()).hexdigest()[:32] if session else ""

    def set_chats(self, shown: list[str], private: list[str], offered: list[str], allowed: list[str]) -> None:
        """Of the chats the person was shown, the ones they keep private, and of those they
        could allow although people from outside are in them, the ones they did; others stay."""
        self.update_policy(
            {
                "teamsPrivate": _ticked(self._policy.teams_private, shown, private),
                "teamsOutside": _ticked(self._policy.teams_outside, offered, allowed),
            }
        )

    def _use_teams(self) -> None:
        self._use_graph()
        self.teams_rules.clear()

    def _use_graph(self) -> None:
        """Who uses the token for Microsoft Graph, after one of the two was turned on or off:
        with neither, it is deleted here and now."""
        self.hosts.use_graph(self._policy.teams_on or self._policy.planner_on)
        # On before off, so that a token both can use passes from one to the other.
        for access, on in sorted(
            ((self.teams, self._policy.teams_on), (self.planner, self._policy.planner_on)), key=lambda one: not one[1]
        ):
            access.use(on)

    def _graph_state(self, access: GraphAccess) -> tuple[str, str]:
        """Whether Teams or Planner is connected, connecting or not, and why not."""
        session = self.store.session
        asks = session is not None and self.signin.asks_person(access.name)
        # An expired token alone is renewed at the next call; one that could not be is no connection.
        failed = access.expired(EXPIRY_WINDOW_SECONDS) and bool(access.why)
        connected = bool(access.token) and session is not None and not asks and not failed
        state = "connecting" if access.is_opening else "connected" if connected else "not connected"
        return state, "" if state != "not connected" else access.why or (AGAIN[access.name] if asks else "")

    def _teams_status(self) -> dict[str, Any]:
        session = self.store.session
        state, why = self._graph_state(self.teams)
        return {
            "on": self._policy.teams_on,
            "state": state,
            "why": why,
            "allowed": session is not None and self._policy.teams_allowed(session.oid, session.tid),
            "level": self._policy.level(TEAMS) or "",
            "only_reads": self.teams.only_reads,
            "private": len(self._policy.teams_private),
            "outside": len(self._policy.teams_outside),
        }

    # -- Planner ------------------------------------------------------------

    async def connect_planner(self) -> None:
        """The person connects Planner, or tries again. It has no level yet: that is a step
        of its own, also when it had one before it was turned off."""
        session = self.store.session
        if session is None:
            raise InvalidPolicy("Sign in to Outlook first.")
        if not self._policy.planner_on:
            account = [session.oid, session.tid]
            self.update_policy({"plannerOn": True, "plannerAccount": account, "levels": {PLANNER: None}})
            self._use_graph()
        if self.planner.works:  # with the token Teams uses
            self.signin.graph_works(PLANNER)
        else:
            self.signin.connect_planner()

    async def turn_off_planner(self) -> None:
        """Ends what opens Planner, and deletes the token unless Teams uses it. Both lists
        stay as they are."""
        self.update_policy({"plannerOn": False, "levels": {PLANNER: None}})
        self._use_graph()
        self.planner_names.clear()
        await self.signin.stop_planner()

    def update_planner(self, level: str | None, assignees: list[str]) -> Policy:
        """How far agents may go, and who they may assign tasks to."""
        self._own_planner()
        return self.update_policy({"levels": {PLANNER: level}, "plannerAssignees": assignees})

    def set_plans(self, shown: list[str], listed: list[str]) -> None:
        """Of the plans the person was shown, the ones agents may write in; others stay."""
        self._own_planner()
        seen = set(shown)
        kept = [plan for plan in self._policy.planner_plans if plan not in seen]
        self.update_policy({"plannerPlans": [*kept, *(plan for plan in listed if plan in seen)]})

    def add_plan(self, plan: str) -> None:
        self._own_planner()
        self.update_policy({"plannerPlans": [*self._policy.planner_plans, plan]})

    def planner_plans_id(self) -> str:
        return self._account_mark("planner-plans")

    def _own_planner(self) -> None:
        """What is set is for the connected account, and for no other."""
        session = self.store.session
        if session is None or not self._policy.planner_on or self._policy.planner_account != (session.oid, session.tid):
            raise InvalidPolicy("Connect Planner first.")

    def allowed_assignees(self) -> AllowedRecipients:
        """Who agents may assign tasks to: the list plus the connected account. An empty
        list allows nobody else."""
        return AllowedRecipients(self._policy.planner_assignees, self.store.account, empty_allows_all=False)

    def _planner_status(self) -> dict[str, Any]:
        state, why = self._graph_state(self.planner)
        return {
            "on": self._policy.planner_on,
            "state": state,
            "why": why,
            "level": self._policy.level(PLANNER) or "",
            "plans": len(self._policy.planner_plans),
        }

    def allowed_recipients(self) -> AllowedRecipients:
        """The guard for sends and invitations: the list plus the connected account."""
        return AllowedRecipients(self._policy.allowed_recipients, self.store.account)

    # -- session ----------------------------------------------------------

    def connect(self, session: Session) -> None:
        """Keep the session a sign-in on the page ended with (signin.py)."""
        self.store.set(session)
        self.sharepoint.use_account()
        account = (session.oid, session.tid)
        if self._policy.teams_account not in (None, account):
            # Another mailbox: Teams is off, and neither list was made for it.
            self.update_policy({"teamsAccount": list(account), "teamsOn": False, "levels": {TEAMS: None}})
            self._use_graph()
        if self._policy.planner_account not in (None, account):
            # Another mailbox: Planner is off, and neither list was made for it.
            self.update_policy({"plannerAccount": list(account), "plannerOn": False, "levels": {PLANNER: None}})
            self._use_graph()
        self.graph.use_account()
        self.teams_rules.clear()
        self.teams_pages.clear()
        self.planner_names.clear()
        self.planner_pages.clear()
        self.pages.clear()
        self.sharepoint_pages.clear()
        self.gate.use_account(session.account)

    async def disconnect(self) -> None:
        """Delete the sign-in, and end a sign-in or renewal under way."""
        await self.signin.stop()
        self.sharepoint.clear()
        self.graph.clear()
        self.store.disconnect()
        self.teams_rules.clear()
        self.teams_pages.clear()
        self.planner_names.clear()
        self.planner_pages.clear()
        self.pages.clear()
        self.sharepoint_pages.clear()
        self.gate.disconnect()

    # -- screening --------------------------------------------------------

    def set_screening(self, on: bool) -> None:
        if on != self.screening.enabled:
            self.pages.clear()  # their links ask for the headers, or don't, as it was before
        self.screening.set_enabled(on)
        if not on:
            self.gate.end_screening()

    def status(self) -> dict[str, Any]:
        """What the /outlook/ page shows: connection and policy, never the token."""
        session = self.store.session
        return {
            "connected": session is not None,
            "account": session.account if session else None,
            "serving": session is not None and serving(self._policy),
            "signin": {
                "available": self.signin.available,
                "signing_in": self.signin.signing_in,
                "step": self.signin.step,
                "message": self._signin_message(),
                "refused": self.hosts.refused(),
                "stopped_by": self.signin.stopped_by,
                "allowed": self.hosts.allowed(),
            },
            "sharepoint": self._sharepoint_status(),
            "teams": self._teams_status(),
            "planner": self._planner_status(),
            "policy": policy_to_json(self._policy),
        }

    def _sharepoint_status(self) -> dict[str, Any]:
        """Each of the person's SharePoint hosts: connected, connecting or not, and why."""
        hosts = []
        for host, what in zip(self.sharepoint.hosts, ("Sites", "OneDrive"), strict=False):
            asks = self.store.session is not None and self.signin.asks_person(host)
            connected = self.sharepoint.cookies(host) is not None and not asks
            state = "connecting" if self.sharepoint.is_opening(host) else "connected" if connected else "not connected"
            why = self.sharepoint.why(host) or (SHAREPOINT_AGAIN if asks else "")
            hosts.append({"what": what, "host": host, "state": state, "why": "" if state != "not connected" else why})
        return {
            "on": bool(self.sharepoint.hosts),
            "hosts": hosts,
            "refused_sites": self.refused_sites(),
        }

    def _signin_message(self) -> str:
        """How the last sign-in ended, or that the kept sign-in can't renew the token."""
        if self.store.session is not None and (problem := self.signin.problem(self.store.connection)):
            return problem
        return OUTCOMES.get(self.signin.outcome, self.signin.outcome)

    async def aclose(self) -> None:
        await self.signin.stop()
        await self.proxy.close()
        await self.gate.aclose()
        await self.client.aclose()
        await self.sharepoint_client.aclose()
        await self.teams_client.aclose()
        await self.planner_client.aclose()
        await self.planner_writer.aclose()
        await self.teams_search.aclose()
        await self.teams_writer.aclose()
        self.screening.close()
