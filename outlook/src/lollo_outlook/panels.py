"""What the header of each panel of the page says while it is collapsed, and which panels
are open (openspec outlook-page-less-text, D3, D4). Pure: from the status the page shows
(`Service.status()`) and screening's state.

A status is made of the words here, a level and numbers, never of a host, a site, a
subject, a sender or a name: those are other people's text. It is marked only when the
person has something to do. Of what holds, the first is shown, and a service that doesn't
work comes before the rest.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .levels import LEVELS, PLANNER, SHAREPOINT, TEAMS
from .sharepoint_paths import host_of

# The ids of the panels that are no service with a level of its own.
HOSTS, EMAIL, SCREENING = "hosts", "email", "screening"
READS = LEVELS[TEAMS][0]
PLANNER_READS = LEVELS[PLANNER][0]


@dataclass(frozen=True)
class Panel:
    text: str = ""
    marked: bool = False
    open: bool = False


@dataclass(frozen=True)
class Screening:
    on: bool
    works: bool
    withheld: int
    unscreened: int = 0  # items agents got without a verdict in the last day


def panels(status: dict[str, Any], screening: Screening, errors: Iterable[str] = ()) -> dict[str, Panel]:
    """Every panel by its id. `errors`: the panels that have one to show, about what the
    person just did."""
    said = {
        HOSTS: _hosts(status["signin"]),
        EMAIL: ("", False),
        SCREENING: _screening(screening),
        SHAREPOINT: _sharepoint(status["sharepoint"], status["policy"]),
        TEAMS: _teams(status["teams"]),
        PLANNER: _planner(status["planner"]),
    }
    opened = {EMAIL, *errors, *([HOSTS] if status["signin"]["stopped_by"] else [])}
    return {name: Panel(text, marked, name in opened) for name, (text, marked) in said.items()}


def _hosts(signin: dict[str, Any]) -> tuple[str, bool]:
    if signin["refused"]:
        return f"{len(signin['refused'])} to review", bool(signin["stopped_by"])
    return f"{len(signin['allowed'])} allowed", False


def _screening(screening: Screening) -> tuple[str, bool]:
    if not screening.on:
        return "Off", False
    if not screening.works:
        return "On, not working", True
    if screening.withheld:
        return f"{screening.withheld} withheld", True
    # Not marked: the count is of the last day, so it stays after screening works again.
    if screening.unscreened:
        return f"On, {screening.unscreened} unscreened", False
    return "On", False


def _sharepoint(sharepoint: dict[str, Any], policy: dict[str, Any]) -> tuple[str, bool]:
    if not sharepoint["on"]:
        return "Off", False
    states = {host["host"]: host["state"] for host in sharepoint["hosts"]}
    if "connecting" in states.values():
        return "Connecting", False
    # A host that holds no listed site is not needed. With none connected nothing works.
    needed = {host_of(site, policy["sharepointAddress"]) for site in policy["sharepointSites"]}
    connected = {host for host, state in states.items() if state == "connected"}
    if not connected or needed - connected:
        return "Sign-in needed", True
    if asked := len(sharepoint["refused_sites"]):
        return f"{asked} site{'s' if asked != 1 else ''} asked for", True
    if not needed:
        return "No sites listed", True
    return "Connected", False


def _connection(service: dict[str, Any]) -> tuple[str, bool] | None:
    """Teams' or Planner's status while agents can't use it for that; None once connected."""
    if not service["on"]:
        return "Off", False
    if service["state"] == "connecting":
        return "Connecting", False
    if service["state"] != "connected":
        return "Not connected", True
    return None


def _teams(teams: dict[str, Any]) -> tuple[str, bool]:
    if said := _connection(teams):
        return said
    if not teams["allowed"]:
        return "Agents can't read", True
    return f"Connected, {READS if teams['only_reads'] else teams['level']}", False


def _planner(planner: dict[str, Any]) -> tuple[str, bool]:
    if said := _connection(planner):
        return said
    level = planner["level"]
    # Without a listed plan agents read, and write nowhere, whatever the level.
    unlisted = level not in ("", PLANNER_READS) and not planner["plans"]
    return f"Connected, {level or 'level off'}{', no plans listed' if unlisted else ''}", False
