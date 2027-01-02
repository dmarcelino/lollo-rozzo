"""The hosts the sign-in browser may reach (openspec outlook-rest-streamed-signin,
D4): Microsoft's fixed list, the hosts the person allowed on the page, kept in
/data/signin-hosts.json apart from the policy, and the hosts the proxy refused
during the current sign-in, kept in memory for the page.

SharePoint's hosts are apart (openspec sharepoint-read-only, D4): the person's two, by
their exact names, and only while SharePoint is on. No other name under sharepoint.com
is ever reached, not even one allowed by hand. Microsoft Graph's host is reached the same
way, by its exact name and only while Teams or Planner is on (openspec teams-read-only, D1,
planner-access, D1).

Only the page changes the person's list. No MCP tool shows or changes it.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections import OrderedDict

log = logging.getLogger("lollo_outlook.signinhosts")

# Microsoft's sign-in and Outlook hosts, each with every name under it. It comes
# from outlook-access's cookie domains and Outlook on the web's own hosts, and is
# finalized from the refused hosts a real sign-in logs (task 8.2). A tenant behind
# Defender for Cloud Apps is reached at "<host>.mcas.ms".
FIXED = (
    "login.microsoftonline.com",
    "login.microsoft.com",
    "login.live.com",
    "account.live.com",
    "microsoftonline.com",
    "msauth.net",
    "msftauth.net",
    "msauthimages.net",
    "msftauthimages.net",
    "microsoftazuread-sso.com",
    "outlook.office.com",
    "outlook.office365.com",
    "outlook.cloud.microsoft",
    "office.com",
    "office365.com",
    "office.net",
    "cloud.microsoft",
    "static.microsoft",
    "mcas.ms",
)
SHAREPOINT_DOMAINS = ("sharepoint.com",)
GRAPH_HOST = "graph.microsoft.com"
HOST = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
MAX_ALLOWED = 50
MAX_REFUSED = 30


class HostError(ValueError):
    """A host the person typed that can't be allowed."""


def normalize(host: str) -> str:
    return host.strip().lower().rstrip(".")


def under(host: str, names: tuple[str, ...] | list[str]) -> bool:
    return any(host == name or host.endswith("." + name) for name in names)


class SigninHosts:
    def __init__(self, path: str):
        self._path = path
        self._allowed: list[str] = self._load()
        self._refused: OrderedDict[str, None] = OrderedDict()
        self._sharepoint: frozenset[str] = frozenset()
        self._graph = False

    def use_sharepoint(self, hosts: tuple[str, ...]) -> None:
        """The person's SharePoint hosts; none while SharePoint is off."""
        self._sharepoint = frozenset(hosts)

    def use_graph(self, on: bool) -> None:
        """Whether Outlook's page may call Microsoft Graph: for Teams or Planner."""
        self._graph = on

    def _load(self) -> list[str]:
        try:
            with open(self._path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as error:
            log.warning("allowed sign-in hosts unreadable (%s); starting with none", type(error).__name__)
            return []
        hosts = raw.get("allowed") if isinstance(raw, dict) else None
        return [h for h in (normalize(x) for x in hosts or [] if isinstance(x, str)) if HOST.fullmatch(h)][:MAX_ALLOWED]

    def _save(self) -> None:
        tmp = f"{self._path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump({"allowed": self._allowed}, handle, indent=2)
        os.replace(tmp, self._path)

    def allows(self, host: str) -> bool:
        host = normalize(host)
        if under(host, SHAREPOINT_DOMAINS):
            return host in self._sharepoint
        if under(host, (GRAPH_HOST,)):
            return self._graph and host == GRAPH_HOST
        return bool(HOST.fullmatch(host)) and (under(host, FIXED) or under(host, self._allowed))

    def allowed(self) -> list[str]:
        return list(self._allowed)

    def refused(self) -> list[str]:
        """Hosts refused since the current sign-in started, not since allowed, that the
        person can allow."""
        apart = (*SHAREPOINT_DOMAINS, GRAPH_HOST)
        return [h for h in self._refused if not self.allows(h) and not under(h, apart)]

    def note_refused(self, host: str) -> None:
        host = normalize(host)
        if not HOST.fullmatch(host):
            return
        self._refused.pop(host, None)
        self._refused[host] = None
        while len(self._refused) > MAX_REFUSED:
            self._refused.popitem(last=False)

    def forget_refused(self) -> None:
        self._refused.clear()

    def allow(self, host: str) -> str:
        host = normalize(host)
        if not HOST.fullmatch(host):
            raise HostError("That is not a host name.")
        if under(host, SHAREPOINT_DOMAINS):
            raise HostError("SharePoint is turned on in its own section, with your SharePoint address.")
        if under(host, (GRAPH_HOST,)):
            raise HostError("Microsoft Graph is used for Teams and Planner alone, each connected in its own section.")
        if under(host, FIXED) or host in self._allowed:
            return host
        if len(self._allowed) >= MAX_ALLOWED:
            raise HostError(f"At most {MAX_ALLOWED} hosts can be allowed.")
        self._allowed.append(host)
        self._save()
        log.info("a sign-in host was allowed")
        return host

    def remove(self, host: str) -> bool:
        host = normalize(host)
        if host not in self._allowed:
            return False
        self._allowed.remove(host)
        self._save()
        log.info("a sign-in host was removed")
        return True
