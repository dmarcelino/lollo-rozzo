"""What an agent may give for a SharePoint page, file, folder or site, turned into one
place on the person's own hosts, or refused (openspec sharepoint-read-only, D6). No
tool builds an address itself: every one goes through here.

- A **server-relative path** (`/sites/finance/Shared Documents/x.docx`) is taken as it
  is, never percent-decoded: `%2e%2e` in one is a name.
- A **full address** is HTTPS on one of the two hosts, without a port or a user name.
  Its path is decoded once, then read as a server-relative path; its query and fragment
  say nothing.
- A **direct link** (`/:x:/r/...`) is what follows the prefix.
- A **viewer link** (`.../_layouts/15/Doc.aspx?sourcedoc={GUID}`) names a document by its
  id: the client asks for its path, which is checked again before its content is read.
- A **sharing link** (`/:x:/s/...`, `/:x:/g/...`) is refused: opening one may add the
  person to those who have access, so it would not be only reading.

For the API a path is escaped for OData first (quotes doubled), then percent-encoded,
and always goes into the `...ByServerRelativePath(decodedUrl='...')` form, which takes
`#` and `%`. The order and the form are ported from sharepoint-access (MIT;
NOTICE-sharepoint-access.txt).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from .levels import onedrive_host, site_of

MAX_PATH = 2000
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_LINK = re.compile(r"/:([a-z]):/([a-z])(/.*)", re.IGNORECASE | re.DOTALL)
_VIEWER = re.compile(r"(/.+)/_layouts/(?:15/)?Doc\.aspx", re.IGNORECASE | re.DOTALL)
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_GUID = re.compile(r"\{?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}?", re.IGNORECASE)

NOT_A_PATH = (
    "give a path such as /sites/name/Shared Documents/file.docx, or the document's full address on the user's SharePoint"
)
SHARING_LINK = (
    "this is a sharing link, which can't be opened from here; ask the user for the document's own address "
    "(in SharePoint: open the document's details and copy its path)"
)


class BadPath(ValueError):
    """An argument that names no place on the person's SharePoint; the message says why."""


@dataclass(frozen=True)
class Place:
    """A place on one of the person's hosts.

    - site: the listed unit, `/sites/name`: what the person's list is asked about;
    - web: the site the API is asked on: `site`, or a site below it when what was given
      says so;
    - path: the server-relative path, or "" when only the document's id is known.
    """

    host: str
    site: str
    web: str
    path: str
    document: str = ""

    @property
    def name(self) -> str:
        return self.path.rpartition("/")[2]


def host_of(site: str, address: str) -> str:
    """The host a site is on: a person's own is on the tenant's OneDrive host."""
    return onedrive_host(address) if site.lower().startswith("/personal/") else address


def _segments(path: str) -> list[str]:
    """The names in a server-relative path; BadPath for one that could lead elsewhere."""
    if not path.startswith("/") or len(path) > MAX_PATH:
        raise BadPath(NOT_A_PATH)
    if "\\" in path or _CONTROL.search(path):
        raise BadPath("a path can't hold a backslash or a control character")
    segments = path[1:].removesuffix("/").split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise BadPath("a path can't hold an empty part, . or ..")
    return segments


def from_path(path: str, address: str) -> Place:
    """The place of a server-relative path, taken as it is."""
    segments = _segments(path)
    if link := _LINK.fullmatch(path):
        raise BadPath(SHARING_LINK if link[2].lower() != "r" else NOT_A_PATH)
    clean = "/" + "/".join(segments)
    site = site_of(clean)
    if not site:
        raise BadPath("only sites (/sites/..., /teams/...) and OneDrives (/personal/...) can be read")
    if any(segment.lower() == "_layouts" for segment in segments):
        raise BadPath(NOT_A_PATH)
    # A page's own site is what precedes its library, so one below the listed site is
    # asked where it is. Another file's address does not say.
    below = [i for i, segment in enumerate(segments) if i >= 2 and segment.lower() == "sitepages"]
    web = "/" + "/".join(segments[: below[0]]) if below else site
    return Place(host_of(site, address), site, web, clean)


def _from_address(text: str, address: str) -> Place:
    # Checked before it is taken apart: urlsplit() drops some of these without a word.
    if "\\" in text or _CONTROL.search(text) or len(text) > 2 * MAX_PATH:
        raise BadPath("an address can't hold a backslash or a control character")
    try:
        parts = urlsplit(text)
        path = unquote(parts.path, errors="strict")
    except ValueError:
        raise BadPath(NOT_A_PATH) from None
    host = parts.netloc.lower()  # with a port or a user name it is neither of the two
    if parts.scheme.lower() != "https" or host not in (address, onedrive_host(address)):
        raise BadPath("only addresses on the user's own SharePoint can be read, over https")
    if link := _LINK.fullmatch(path):
        if link[2].lower() != "r":
            raise BadPath(SHARING_LINK)
        path = link[3]
    if viewer := _VIEWER.fullmatch(path):
        return _on(host, _document(viewer[1], parts.query, address))
    return _on(host, from_path(path, address))


def _on(host: str, place: Place) -> Place:
    if place.host != host:
        raise BadPath("that site is not on that host")
    return place


def _document(web: str, query: str, address: str) -> Place:
    ids = [value for key, value in parse_qsl(query) if key.lower() == "sourcedoc"]
    found = _GUID.fullmatch(ids[0].strip()) if len(ids) == 1 else None
    if not found:
        raise BadPath("this viewer link names no document")
    place = from_path(web, address)
    return Place(place.host, place.site, place.path, "", found[1].lower())


def read(given: object, address: str) -> Place:
    """The place an agent's argument names, or BadPath."""
    text = given.strip() if isinstance(given, str) else ""
    if _SCHEME.match(text):
        return _from_address(text, address)
    return from_path(text, address)


def document(given: object, address: str) -> Place:
    """The place of a page or file: more than a site."""
    place = read(given, address)
    if not place.document and place.path == place.site:
        raise BadPath("that is a site, not a document")
    return place


# ── into the API's addresses ─────────────────────────────────────────────────


def _literal(path: str) -> str:
    """A path as an OData text in an address: escaped for OData, then percent-encoded."""
    return "%27" + quote(path.replace("'", "''"), safe="") + "%27"


def web_url(host: str, web: str) -> str:
    return f"https://{host}{quote(web, safe='/')}/_api/web"


def file_url(host: str, web: str, path: str) -> str:
    return f"{web_url(host, web)}/GetFileByServerRelativePath(decodedUrl={_literal(path)})"


def folder_url(host: str, web: str, path: str) -> str:
    return f"{web_url(host, web)}/GetFolderByServerRelativePath(decodedUrl={_literal(path)})"


def document_url(host: str, web: str, document_id: str) -> str:
    """`document_id` is a GUID that read() checked."""
    return f"{web_url(host, web)}/GetFileById(%27{document_id}%27)"
