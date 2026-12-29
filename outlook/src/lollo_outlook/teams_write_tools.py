"""The MCP tool that writes to the person in Teams (openspec teams-self-messages): one message
to their own chat with themselves, and to nobody else.

It takes no chat, recipient or address, and refuses an argument it doesn't know: an agent that
adds a colleague's address must not believe that the colleague got the message. The level is
checked when it runs, and again by the writer right before each request. A message that got no
answer is never repeated: the tool says that it doesn't know, and that the user can look. An
agent can't look itself, since that chat stays closed to reading (`is_chat_id`).
"""

from __future__ import annotations

import asyncio
from typing import Any

from anyio import to_thread
from mcp.server.mcpserver.tools import Tool
from mcp.types import ToolAnnotations

from . import teams_format
from .config import TEAMS_TOOL_SECONDS
from .graph_session import NO_SENDING
from .levels import TEAMS
from .planner_write_tools import strict
from .service import Service
from .teams_client import TeamsError
from .teams_format import MAX_NAME, MAX_TEXT, BadText
from .teams_rules import Refused
from .teams_writer import Progress
from .tokens import LostAccess

ONLY_THE_USER = (
    "nothing was sent: this tool writes only to the user, in their own chat, and takes only agent and text. It can't write to "
    "anyone else"
)
SENT = "Sent to the user's own chat in Teams."
UNMARKED = "It was sent, but it may not show as unread. Don't send it again."
UNKNOWN = (
    "Microsoft gave no answer, so it is not known whether the message was sent. Don't send it again: the user can look in their own "
    "chat in Teams, which you can't read."
)


def teams_write_tools(service: Service) -> list[Tool]:
    def check() -> None:
        policy, session = service.policy, service.store.session
        if not policy.teams_on:
            raise Refused("Teams is off. The user can connect it on the Outlook page, and set it to self-messages there")
        if session is None:
            raise LostAccess("Outlook is not connected")
        if not policy.teams_writes(session.oid, session.tid):
            raise Refused(
                f"Teams is set to {policy.level(TEAMS) or 'off'}; this needs Teams at self-messages. The user can set it on the Outlook page"
            )
        if service.teams.only_reads:
            raise Refused(f"{NO_SENDING.rstrip('.')}, so agents can only read chats there")

    async def teams_message_user(agent: str, text: str) -> dict[str, Any]:
        progress, error = Progress(), None
        try:
            check()
            async with asyncio.timeout(TEAMS_TOOL_SECONDS):
                # Long markup takes some milliseconds: off the event loop.
                content = await to_thread.run_sync(teams_format.message, agent, text)
                async with service.graph_turn:
                    await service.teams_writer.message(content, check, progress)
        except (BadText, Refused, TeamsError, LostAccess, TimeoutError) as raised:
            error = raised
        if progress.sent:
            return {"ok": True, "message": SENT} if progress.marked else {"ok": True, "message": UNMARKED}
        if progress.waiting:
            return {"error": UNKNOWN}
        if isinstance(error, BadText):
            return {"error": f"{str(error)[:1].upper()}{str(error)[1:]}."}
        if isinstance(error, TimeoutError):
            return {"error": "Teams took too long. Nothing was sent; try again in a minute."}
        why = str(error).rstrip(".")
        if isinstance(error, LostAccess):
            why = f"Teams can't be reached right now: {why}. The Outlook page shows the user its state"
        return {"error": f"{why[:1].upper()}{why[1:]}. Nothing was sent."}

    description = (
        "Send one message to the user in Microsoft Teams, in their own chat with themselves. It reaches only the user: it can't "
        "write to anyone else. Use it for an alert when something is worth the user's attention, or for a draft the user can copy "
        "into another chat; not for an answer you give in this conversation anyway. Needs Teams at self-messages. "
        f"agent: your own name, at most {MAX_NAME} characters. The message starts with a line that says it is from that name, which "
        "nothing checks: the user is told that it is only what you call yourself. "
        f"text: at most {MAX_TEXT:,} characters, as Markdown: bold, italic, strikethrough, bulleted and numbered lists, quotes, "
        "inline code and code blocks. Anything else, such as headings, tables and HTML, shows as typed. A link shows its whole "
        "address, a picture only its description and address. There are no mentions and no attachments. "
        "When the answer says that the message was sent, or that it is not known whether it was, don't send it again."
    )
    hints = ToolAnnotations(title="Write to the user in Teams", read_only_hint=False, destructive_hint=False, open_world_hint=True)
    return [strict(Tool.from_function(teams_message_user, description=description, annotations=hints), ONLY_THE_USER)]
