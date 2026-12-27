"""A fake SharePoint and helpers for its tests (openspec sharepoint-read-only). It answers
as Microsoft documents its classic REST API, and as design.md assumes where that is not
documented (A1-A7): no real tenant was at hand. It refuses what the sidecar must never
send: another method, host or scheme."""

from __future__ import annotations

import json
import re
import time
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from .conftest import EMAIL

SITES = "example.sharepoint.com"
ONEDRIVE = "example-my.sharepoint.com"
GUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
OTHER_GUID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
NAMES = {SITES: "fedauth-sites-1234567890", ONEDRIVE: "fedauth-onedrive-1234567890"}


def fedauth(host: str, value: str = "") -> dict[str, Any]:
    return {"name": "FedAuth", "value": value or NAMES[host], "domain": host, "path": "/", "expires": -1, "httpOnly": True, "secure": True}


def rtfa(value: str = "rtfa-canary-1234567890") -> dict[str, Any]:
    return {"name": "rtFa", "value": value, "domain": ".sharepoint.com", "path": "/", "expires": time.time() + 86400, "secure": True}


class Stream(httpx.AsyncByteStream):
    """A body sent in pieces, which counts what was taken of it."""

    def __init__(self, data: bytes, piece: int = 65536):
        self.data, self.piece, self.taken = data, piece, 0

    async def __aiter__(self):
        for at in range(0, len(self.data), self.piece):
            self.taken += 1
            yield self.data[at : at + self.piece]


class FakeSharepoint:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.account = EMAIL
        # The FedAuth values each host takes; every other one is expired.
        self.valid = {host: {value} for host, value in NAMES.items()}
        self.expired_answer = httpx.Response(302, headers={"location": "https://login.microsoftonline.com/common/oauth2/authorize"})
        self.webs = {"/sites/finance": "Finance", "/sites/hr": "HR", "/personal/alfred_example_com": "Alfred"}
        self.no_access: set[str] = set()  # webs the person may not open
        # By server-relative path.
        self.files: dict[str, dict[str, Any]] = {}
        self.folders: set[str] = {"/sites/finance/Shared Documents"}
        self.lists: list[dict[str, Any]] = []
        self.ids: dict[str, str] = {}
        self.results: list[dict[str, str]] = []
        self.search_rows = 100
        self.status: list[tuple[str, httpx.Response]] = []  # answers by a piece of the address
        self.stream: Stream | None = None

    def put(self, path: str, data: bytes = b"data", stated: int | None = None, **page: Any) -> str:
        self.files[path] = {"data": data, "stated": len(data) if stated is None else stated, **page}
        return path

    def result(self, url: str, title: str = "Result") -> None:
        self.results.append({"Title": title, "Path": url, "Size": "12", "LastModifiedTime": "2026-01-20T09:00:00Z"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def asked(self, piece: str = "") -> list[str]:
        return [str(r.url) for r in self.requests if piece in str(r.url)]

    def _web_of(self, path: str) -> str:
        return max((w for w in self.webs if (path + "/").startswith(w + "/")), key=len, default="")

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        assert request.method == "GET" and request.url.scheme == "https" and host in NAMES, request.url
        assert "authorization" not in request.headers and "x-anchormailbox" not in request.headers
        raw = request.url.raw_path.decode()
        for piece, response in self.status:
            if piece in str(request.url):
                return response
        cookies = dict(c.split("=", 1) for c in request.headers.get("cookie", "").split("; ") if c)
        if cookies.get("FedAuth") not in self.valid[host]:
            return self.expired_answer
        path, _, query = raw.partition("?")
        web, _, rest = path.partition("/_api/")
        web = unquote(web)
        if rest == "web/currentuser":
            if web in self.no_access:  # "" is the root site
                return httpx.Response(403, json={"error": "denied"})
            if web and web not in self.webs:
                return httpx.Response(404, json={"error": "no site"})
            return httpx.Response(200, json={"LoginName": f"i:0#.f|membership|{self.account}"})
        if rest == "search/query":
            return self._search(httpx.QueryParams(query))
        if web in self.no_access:
            return httpx.Response(403, json={"error": "denied"})
        if web not in self.webs:
            return httpx.Response(404, json={"error": "no site"})
        return self._web(web, rest, httpx.QueryParams(query))

    def _web(self, web: str, rest: str, query: httpx.QueryParams) -> httpx.Response:
        if rest == "web":
            return httpx.Response(200, json={"Title": self.webs[web]})
        if rest == "web/lists":
            return httpx.Response(200, json={"value": self.lists})
        if found := re.fullmatch(r"web/GetFileById\(%27([0-9a-f-]{36})%27\)", rest):
            path = self.ids.get(found[1])
            return httpx.Response(200, json={"ServerRelativeUrl": path}) if path else httpx.Response(404, json={})
        found = re.fullmatch(r"web/Get(File|Folder)ByServerRelativePath\(decodedUrl=%27(.*)%27\)(.*)", rest)
        assert found, rest
        assert "'" not in found[2], "a quote that was not encoded"
        path, more = unquote(found[2]).replace("''", "'"), found[3]
        return self._file(web, path, more, query) if found[1] == "File" else self._folder(web, path, more)

    def _file(self, web: str, path: str, more: str, query: httpx.QueryParams) -> httpx.Response:
        file = self.files.get(path)
        if file is None or self._web_of(path) != web:
            return httpx.Response(404, json={"error": "no file"})
        if more == "":
            return httpx.Response(200, json={"Exists": True, **self._row(path)})
        if more == "/$value":
            self.stream = Stream(file["data"])
            return httpx.Response(200, stream=self.stream)
        assert more == "/ListItemAllFields", more
        name = query["$select"]
        if name not in file:
            return httpx.Response(400, json={"error": "no such field"})
        return httpx.Response(200, json={name: file[name]})

    def _row(self, path: str) -> dict[str, Any]:
        return {
            "Name": path.rpartition("/")[2],
            "ServerRelativeUrl": path,
            "Length": str(self.files[path]["stated"]),
            "TimeLastModified": "2026-01-20T09:00:00Z",
        }

    def _folder(self, web: str, path: str, more: str) -> httpx.Response:
        # The site that does not own a folder answers for it too: empty, and 200.
        here = path in self.folders and self._web_of(path) == web
        if more == "":
            return httpx.Response(200, json={"Exists": here})
        inside = path + "/"
        rows: list[dict[str, Any]] = []
        if here and more == "/Files":
            rows = [self._row(p) for p in self.files if p.startswith(inside) and "/" not in p[len(inside) :]]
        if here and more == "/Folders":
            rows = [
                {"Name": p.rpartition("/")[2], "ServerRelativeUrl": p, "TimeLastModified": "2026-01-20T09:00:00Z"}
                for p in self.folders
                if p.startswith(inside) and "/" not in p[len(inside) :]
            ]
        return httpx.Response(200, json={"value": rows})

    def _search(self, query: httpx.QueryParams) -> httpx.Response:
        start, rows = int(query["startrow"]), int(query["rowlimit"])
        cells = [{"Cells": [{"Key": k, "Value": v} for k, v in r.items()]} for r in self.results[start : start + rows]]
        table = {"RowCount": len(cells), "TotalRows": len(self.results), "Table": {"Rows": cells}}
        return httpx.Response(200, json={"PrimaryQueryResult": {"RelevantResults": table}})

    @property
    def sent_query(self) -> str:
        """The last search's text, as SharePoint reads it."""
        text = httpx.QueryParams(urlsplit(self.asked("/_api/search/")[-1]).query)["querytext"]
        assert text.startswith("'") and text.endswith("'")
        return text[1:-1].replace("''", "'")


def turn_on(service: Any, *sites: str, connected: bool = True) -> None:
    """SharePoint on with these sites and, unless told otherwise, both hosts connected."""
    service.update_policy(
        {"levels": {"mail": "readonly", "sharepoint": "readonly"}, "sharepointAddress": SITES, "sharepointSites": list(sites)}
    )
    for host in NAMES if connected else ():
        service.sharepoint.keep(service.store.connection, host, [fedauth(host), rtfa()])


def downloaded(client: Any, file: str) -> dict[str, Any]:
    """sharepoint_download_file over /mcp: its answer is one text, without a second copy."""
    result = raw_call(client, "sharepoint_download_file", {"file": file})
    assert result.get("structuredContent") is None and len(result["content"]) == 1
    return json.loads(result["content"][0]["text"])


def raw_call(client: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    r = client.post(
        "http://lollo-outlook:8000/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]
