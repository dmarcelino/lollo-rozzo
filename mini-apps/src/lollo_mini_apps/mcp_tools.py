"""The MCP tools agents get (mini-apps/agent-tools): create an app, save a
version, read an app's code, list apps and versions. None reads app data or
grants or access requests, and none publishes, restores, shares, deletes or
answers a request: those are the person's, on the app's page on the lollo host."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .config import LIBRARIES, MAX_VERSION_BYTES
from .service import Problem, Service

INSTRUCTIONS = (
    "Mini Apps: small web apps you write for the person (a shopping list, a budget with charts, a trip planner), "
    "which they open at their own URL, use without you, and may share with other people. Load the mini-apps skill "
    "before creating or changing one: it has the file format, the lollo SDK for data, the libraries and the "
    "migration steps. An app is one HTML file run in a sandbox that blocks fetch, CDNs and external files (never "
    "promise the person it has no network: browsers leave a few channels open); its data goes through the SDK "
    "only. You never see an app's data, and only the person publishes, shares, restores or deletes an app, or "
    "answers access requests, on its page: give them the url (where the app opens) or manage_url (its page) from "
    "the result."
)


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except Problem as e:
        return {"error": str(e)}


def build_server(service: Service) -> MCPServer:
    server = MCPServer(name="mini-apps", instructions=INSTRUCTIONS)
    ro = {"read_only_hint": True, "open_world_hint": False}
    libs = ", ".join(f"{n} (global {g})" for n, (_f, g) in LIBRARIES.items())

    @server.tool(
        description="Create a Mini App from one whole HTML file (at most "
        f"{MAX_VERSION_BYTES // 1024} KiB, scripts and styles inline; the window.lollo SDK is always there). "
        f"libraries: any of {libs}, inlined for you. agent: your own name, shown to the person as your claim. "
        "The app starts private to the person; returns its id and URL.",
        annotations=ToolAnnotations(title="Create a Mini App", read_only_hint=False, open_world_hint=False),
    )
    async def app_create(
        name: str,
        html: str,
        libraries: list[str] | None = None,
        description: str | None = None,
        agent: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        return _call(service.create_app, name, html, libraries, description, agent, note)

    @server.tool(
        description="Save a new version of an app: its whole HTML file again, its libraries, and optional "
        "migration steps when the shape of its stored data changes (rename_collection, rename_field, set_default, "
        "map_values, drop_field, drop_collection; see the mini-apps skill). Unshared apps go live at once; shared "
        "ones become a draft the person publishes on the app's page. name and description change them when given.",
        annotations=ToolAnnotations(title="Save a Mini App version", read_only_hint=False, open_world_hint=False),
    )
    async def app_save_version(
        app_id: str,
        html: str,
        libraries: list[str] | None = None,
        steps: list[dict[str, Any]] | None = None,
        name: str | None = None,
        description: str | None = None,
        agent: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        return _call(service.save_version, app_id, html, libraries, steps, name, description, agent, note)

    @server.tool(
        description="Read an app's code: its HTML, libraries and migration steps, of the newest version or the "
        "one given, with the newest and the published version numbers. Never its data.",
        annotations=ToolAnnotations(title="Read a Mini App", **ro),
    )
    async def app_get(app_id: str, version: int | None = None) -> dict[str, Any]:
        return _call(service.get_app, app_id, version)

    @server.tool(
        description="List the stack's Mini Apps: id, name, description, URL, newest and published version, and "
        "whether a draft waits for the person to publish it.",
        annotations=ToolAnnotations(title="List Mini Apps", **ro),
    )
    async def app_list() -> dict[str, Any]:
        return {"apps": service.list_apps()}

    @server.tool(
        description="List an app's versions, newest first: when each was saved, the agent's name and note, how "
        "many migration steps it has, which is published, and which restored an earlier one.",
        annotations=ToolAnnotations(title="List Mini App versions", **ro),
    )
    async def app_versions(app_id: str) -> dict[str, Any]:
        out = _call(service.list_versions, app_id)
        return out if isinstance(out, dict) else {"versions": out}

    return server
