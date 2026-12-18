"""Who sent a message, as far as Exchange vouches for it (openspec screen-outlook-mail,
D5): whether the sender is verified, and whether the person trusts it.

Only what Exchange wrote when it delivered the message counts, and every doubt reads
as "not verified". The rules come from Microsoft's documentation and have not been
checked on a real mailbox yet (task 8.1); outlook/README.md says what that means.

Pure: no I/O. `message` is a message fetched with its transport headers, which outlook_client
hands on as internetMessageHeaders.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .screening import address

RESULTS = "authentication-results"
# Written by Exchange in this organization. X-MS-Exchange-CrossTenant-AuthAs speaks
# of the sender's organization, which can be a stranger's: never read here.
AUTH_AS = "x-ms-exchange-organization-authas"

_COMMENT = re.compile(r"\([^()]*\)")
_PROPERTY = re.compile(r"[a-z.]+=[^\s;]*")


def _headers(message: dict[str, Any]) -> list[tuple[str, str]]:
    """(lowercase name, value) of each header, newest first, as they were written."""
    raw = message.get("internetMessageHeaders")
    out = []
    for header in raw if isinstance(raw, list) else []:
        if isinstance(header, dict) and isinstance(header.get("name"), str) and isinstance(header.get("value"), str):
            out.append((header["name"].strip().lower(), header["value"]))
    return out


def _result(value: str) -> dict[str, str] | None:
    """The dmarc, compauth and header.from of one Authentication-Results header, ""
    for one it lacks; None when it isn't shaped as Exchange writes it: it names a
    server first, says one of them twice, or has a comment that doesn't close."""
    flat = value.lower()
    while (shorter := _COMMENT.sub(" ", flat)) != flat:
        flat = shorter
    if "(" in flat or ")" in flat:
        return None
    words = flat.replace(";", " ").split()
    if not words or "=" not in words[0]:
        return None
    out = {"dmarc": "", "compauth": "", "header.from": ""}
    for word in words:
        if not _PROPERTY.fullmatch(word):
            continue
        name, _, got = word.partition("=")
        if name in out:
            if out[name]:
                return None
            out[name] = got
    return out


def is_verified(message: dict[str, Any]) -> bool:
    """Exchange vouches for the sender: DMARC and the composite check passed for its
    domain, or a signed-in account of this organization sent it."""
    sender = address(message.get("from") or message.get("sender"))
    if not sender:
        return False
    headers = _headers(message)
    # The topmost is Exchange's; one below it came with the message.
    top = next((value for name, value in headers if name == RESULTS), None)
    result = _result(top) if top is not None else None
    if result and result["dmarc"] == result["compauth"] == "pass":
        return result["header.from"] == sender.rpartition("@")[2]
    auth_as = [value.strip().lower() for name, value in headers if name == AUTH_AS]
    if not auth_as or any(value != "internal" for value in auth_as):
        return False
    return top is None or (result is not None and "fail" not in (result["dmarc"], result["compauth"]))


def is_own(message: dict[str, Any], account: str | None) -> bool:
    """The person's own text: a draft, or the copy of what the connected account sent,
    which has no header of a delivery. Never by its folder: an agent can move a
    stranger's mail into Sent Items."""
    if message.get("isDraft") is True:
        return True
    if not account or address(message.get("from") or message.get("sender")) != account.lower():
        return False
    return not any(name in ("received", RESULTS, AUTH_AS) for name, _ in _headers(message))


def is_trusted(message: dict[str, Any], account: str | None, allowed: Iterable[str], listed: Iterable[str]) -> bool:
    """The person's own text, or a verified sender whose exact address is the
    account's, one of the person's (ALLOWED_USERS) or on the page's list."""
    if is_own(message, account):
        return True
    if not is_verified(message):
        return False
    known = {a.lower() for a in (account or "", *allowed, *listed) if a}
    return address(message.get("from") or message.get("sender")) in known
