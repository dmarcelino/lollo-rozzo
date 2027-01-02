"""What the person typed or pasted into the page's SharePoint form, turned into the
address and the sites the policy takes (openspec sharepoint-read-only, D7).

People copy from the address bar, so both fields take a whole link: its host is the
address, `-my` left out, and the first two segments of its path are the site. Nothing is
opened or asked for. `levels.py` stays strict and checks the result; what is not
understood is left as typed, for it to refuse.

Three things are never done without the person seeing them:
- A link to a page or folder stands for its whole site, the smallest thing the list
  holds. `whole` names those, and the page shows the result before it is saved.
- A site on another company's SharePoint is never taken as the site of that name on the
  person's own. `elsewhere` names those.
- A site listed for one address is never kept for another. The form carries the sites it
  was shown with and whose they are; with another address they go, and only what a link
  to the new address names again stays.

`static/sharepoint.js` does the same as the person pastes. Both are tested with
`tests/sharepoint_form_cases.json`; change them together.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

from .levels import sharepoint_address, site_entry

_REFUSED = re.compile(r"[\\\x00-\x1f\x7f-\x9f]")
_LINK = re.compile(r"(?:https?://)?([^/?#]*)([^?#]*)", re.IGNORECASE)
_DIRECT = re.compile(r"/:[a-z]:/([a-z])(?=/)", re.IGNORECASE)
_ONEDRIVE = "-my.sharepoint.com"
_IS_LINK = re.compile(r"https?://|[a-z0-9-]+\.sharepoint\.com", re.IGNORECASE)
_NEXT = re.compile(r",\s*(?=https?://|/|[a-z0-9-]+\.sharepoint\.com)", re.IGNORECASE)


@dataclass(frozen=True)
class Link:
    """- address: the tenant's, or "" for a path alone;
    - site: as the list keeps it, or "" when the link doesn't say;
    - within: it names something inside the site."""

    address: str
    site: str
    within: bool


@dataclass(frozen=True)
class Tidy:
    """- whole: the sites a link to something inside them was turned into;
    - elsewhere: links to another tenant, left as typed, each with its address;
    - unnamed: links that don't say which site, left as typed."""

    address: str
    sites: tuple[str, ...]
    whole: tuple[str, ...]
    elsewhere: tuple[tuple[str, str], ...]
    unnamed: tuple[str, ...]


def read_link(value: str) -> Link | None:
    """What a link or a path names, or None for one that is on no tenant's SharePoint."""
    text = value.strip()
    found = _LINK.match(text)
    if not found or _REFUSED.search(text):
        return None
    host, path = found[1].lower(), found[2]
    address, onedrive = "", host.endswith(_ONEDRIVE)
    if not text.startswith("/"):
        address = sharepoint_address(host.removesuffix(_ONEDRIVE) + ".sharepoint.com" if onedrive else host)
        if not address:
            return None
    if direct := _DIRECT.match(path):
        if direct[1].lower() != "r":  # a sharing link: a code, not a path
            return Link(address, "", False)
        path = path[direct.end() :]
    segments = path.split("/")
    site = _site(segments[1], segments[2]) if len(segments) > 2 else ""
    # /sites/x on the OneDrive host is not the /sites/x the list would mean.
    if address and site and site.startswith("/personal/") != onedrive:
        site = ""
    return Link(address, site, bool(site) and any(segments[3:]))


def _site(kind: str, name: str) -> str:
    try:
        site = site_entry(f"/{kind}/{unquote(name, errors='strict')}")
    except ValueError:
        return ""
    return "" if "," in site else site  # a comma parts the list's entries


def _entries(text: str) -> list[str]:
    """One per line or comma; a comma inside a link is the link's own."""
    out: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        out += _NEXT.split(line) if _IS_LINK.match(line.strip()) else line.split(",")
    return [entry.strip() for entry in out if entry.strip()]


def tidy(address: str, sites: str, shown: str = "", shown_for: str = "") -> Tidy:
    """The form's two fields as the policy takes them, as far as they are understood.
    `shown` are the sites the form was shown with, one per line, and `shown_for` the
    address they are on."""
    given = None if address.strip().startswith("/") else read_link(address)
    kept = given.address if given else address.strip()
    listed: list[tuple[str, str]] = []  # each entry, and how it was given
    elsewhere: list[tuple[str, str]] = []
    unnamed: list[str] = []
    for entry in _entries(sites):
        if site := site_entry(entry):
            listed.append((site, "name"))
            continue
        link = read_link(entry)
        if link is None:
            listed.append((entry, ""))
            continue
        kept = kept or link.address
        if link.address and link.address != kept:
            listed.append((entry, ""))
            if sharepoint_address(kept):
                elsewhere.append((entry, link.address))
        elif not link.site:
            listed.append((entry, ""))
            if link.address:
                unnamed.append(entry)
        else:
            listed.append((link.site, "part" if link.within else "link"))
    if given and given.site:
        listed.append((given.site, "part" if given.within else "link"))
    if shown_for and sharepoint_address(kept) and kept != shown_for:
        earlier = {site.strip().lower() for site in shown.splitlines()}
        listed = [(entry, how) for entry, how in listed if how != "name" or entry.lower() not in earlier]
    # A part of a site that is listed anyway widens nothing.
    named = {entry.lower() for entry, how in listed if how in ("name", "link")}
    whole = [entry for entry, how in listed if how == "part" and entry.lower() not in named]
    return Tidy(kept, _once([entry for entry, _ in listed]), _once(whole), tuple(elsewhere), tuple(unnamed))


def _once(entries: list[str]) -> tuple[str, ...]:
    out: dict[str, str] = {}
    for entry in entries:
        out.setdefault(entry.lower(), entry)
    return tuple(out.values())
