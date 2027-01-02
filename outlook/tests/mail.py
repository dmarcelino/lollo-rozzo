"""Synthetic mail as Microsoft documents it (openspec screen-outlook-mail, D5), for
the fake Graph in conftest.py. No mailbox was at hand when this was written: the
header formats are from Microsoft's page on Microsoft 365 message headers, the rest
from the Graph reference. Each builder returns a Graph message with its headers, the
newest first as in a message's source."""

from __future__ import annotations

from typing import Any

ME = "alfred@gmail.com"
STRANGER = "hal@example.com"
COLLEAGUE = "lucius@gmail.com"

RECEIVED = ("Received", "from mail.example.com (192.0.2.1) by mx.example.com; Tue, 20 Jan 2026 09:00:00 +0000")


def person(address: str, name: str = "") -> dict[str, Any]:
    return {"emailAddress": {"name": name or address, "address": address}}


def message(sender: str = STRANGER, subject: str = "Lunch", body: str = "<p>Friday?</p>", **over: Any) -> dict[str, Any]:
    return {
        "subject": subject,
        "from": person(sender),
        "sender": person(sender),
        "replyTo": [],
        "toRecipients": [person(ME)],
        "ccRecipients": [],
        "receivedDateTime": "2026-01-20T09:00:00Z",
        "isRead": False,
        "isDraft": False,
        "hasAttachments": False,
        "body": {"contentType": "html", "content": body},
        # Graph makes it from the whole body, hidden text included.
        "bodyPreview": body[:255],
        "internetMessageHeaders": [],
        **over,
    }


def headers(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"name": name, "value": value} for name, value in pairs]


def results(dmarc: str, compauth: str, domain: str, reason: str = "100") -> tuple[str, str]:
    """Authentication-Results as Exchange writes it: no server name in front."""
    return (
        "Authentication-Results",
        f"spf={dmarc} (sender IP is 192.0.2.1) smtp.mailfrom={domain}; dkim={dmarc} (signature was verified) "
        f"header.d={domain};dmarc={dmarc} action=none header.from={domain};compauth={compauth} reason={reason}",
    )


ANONYMOUS = ("X-MS-Exchange-Organization-AuthAs", "Anonymous")
INTERNAL = ("X-MS-Exchange-Organization-AuthAs", "Internal")


def domain_of(address: str) -> str:
    return address.rpartition("@")[2]


def outside(sender: str = STRANGER, **over: Any) -> dict[str, Any]:
    """From another organization, and DMARC passed."""
    got = headers(ANONYMOUS, results("pass", "pass", domain_of(sender)), RECEIVED)
    return message(sender, internetMessageHeaders=got, **over)


def failed(sender: str = STRANGER, **over: Any) -> dict[str, Any]:
    """Claims `sender`, and Exchange recorded that DMARC failed."""
    got = headers(ANONYMOUS, results("fail", "fail", domain_of(sender), "000"), RECEIVED)
    return message(sender, internetMessageHeaders=got, **over)


def forged_result(sender: str = STRANGER, **over: Any) -> dict[str, Any]:
    """The same, and it brought a header of its own that says DMARC passed."""
    domain = domain_of(sender)
    got = headers(ANONYMOUS, results("fail", "fail", domain, "000"), RECEIVED, results("pass", "pass", domain))
    return message(sender, internetMessageHeaders=got, **over)


def forged_internal(sender: str = STRANGER, **over: Any) -> dict[str, Any]:
    """It brought a mark of its own that says it was sent inside the organization."""
    got = headers(ANONYMOUS, results("fail", "fail", domain_of(sender), "000"), RECEIVED, INTERNAL)
    return message(sender, internetMessageHeaders=got, **over)


def other_tenant(sender: str = STRANGER, **over: Any) -> dict[str, Any]:
    """Sent inside some other Microsoft 365 organization, without DMARC."""
    got = headers(
        ("X-MS-Exchange-CrossTenant-AuthAs", "Internal"),
        ANONYMOUS,
        results("none", "none", domain_of(sender), "405"),
        RECEIVED,
    )
    return message(sender, internetMessageHeaders=got, **over)


def inside(sender: str = COLLEAGUE, **over: Any) -> dict[str, Any]:
    """From a colleague's signed-in account, in the same organization."""
    domain = domain_of(sender)
    result = ("Authentication-Results", f"dkim=none (message not signed) header.d=none;dmarc=none action=none header.from={domain};")
    return message(sender, internetMessageHeaders=headers(INTERNAL, result, RECEIVED), **over)


def draft(**over: Any) -> dict[str, Any]:
    return message(ME, isDraft=True, **over)


def sent(**over: Any) -> dict[str, Any]:
    """The copy in Sent Items of what the person sent: never delivered to them."""
    return message(ME, toRecipients=[person(STRANGER)], **over)
