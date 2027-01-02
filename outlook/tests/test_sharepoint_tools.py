"""SharePoint's tools over /mcp, against a fake SharePoint and a fake screen (openspec
sharepoint-read-only, sharepoint-reading)."""

from __future__ import annotations

import base64
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from starlette.testclient import TestClient

from lollo_outlook import sharepoint_tools
from lollo_outlook.app import create_app
from lollo_outlook.sharepoint_tools import MAX_SENT_QUERY, SEARCH_ROWS, Refused, check_query

from . import mail
from .conftest import EMAIL, ORIGIN, PEER, call_tool, connect, session, verdict
from .sharepoint import GUID, NAMES, ONEDRIVE, OTHER_GUID, SITES, downloaded, fedauth, turn_on

DOCS = "/sites/finance/Shared Documents"
PAGE = "/sites/finance/SitePages/Plan.aspx"
TOOLS = {
    "sharepoint_sites": {},
    "sharepoint_libraries": {"site": "/sites/finance"},
    "sharepoint_list_folder": {"folder": DOCS},
    "sharepoint_search": {"query": "plan"},
    "sharepoint_read_page": {"page": PAGE},
    "sharepoint_download_file": {"file": f"{DOCS}/a.docx"},
}
STEERS = verdict("suspect", "steers_assistant@own")


@pytest.fixture
def on(service, fake_sharepoint, fake_screen):
    connect(service)
    service.gate.use_account(EMAIL)
    turn_on(service, "/sites/finance")
    fake_sharepoint.put(f"{DOCS}/a.docx", b"PK document")
    fake_sharepoint.put(PAGE, Title="Plan", CanvasContent1="<p>Grow 5%.</p>")
    fake_screen.rules = {"flagged": STEERS}
    return service


@pytest.fixture
def client(on, authenticator):
    with TestClient(create_app(on, authenticator, ORIGIN), base_url=ORIGIN, client=PEER) as client:
        yield client


@pytest.fixture
def tools(client):
    def call(name, **args):
        return downloaded(client, args["file"]) if name == "sharepoint_download_file" else call_tool(client, name, args)

    return call


# ── the list, on every tool ──────────────────────────────────────────────────


@pytest.mark.parametrize("name", TOOLS)
def test_every_tool_works_on_a_listed_site_with_gets_only(tools, fake_sharepoint, name):
    out = tools(name, **TOOLS[name])
    assert "error" not in out and "untrusted" in out["note"]
    assert fake_sharepoint.requests and {r.method for r in fake_sharepoint.requests} == {"GET"}


@pytest.mark.parametrize("name", TOOLS)
def test_every_tool_is_refused_while_it_is_off_or_nothing_is_listed(on, tools, fake_sharepoint, name):
    on.update_policy({"sharepointSites": []})
    out = tools(name, **TOOLS[name])
    assert set(out) == {"error"} and "listed no SharePoint site" in out["error"] and "Outlook page" in out["error"]
    on.update_policy({"levels": {"sharepoint": None}})
    assert "SharePoint is off" in tools(name, **TOOLS[name])["error"]
    assert fake_sharepoint.requests == []


@pytest.mark.parametrize("name", [n for n in TOOLS if TOOLS[n]])
def test_every_tool_is_refused_on_another_site(on, tools, fake_sharepoint, name):
    args = {k: v.replace("/sites/finance", "/sites/hr") for k, v in TOOLS[name].items()}
    if name == "sharepoint_search":
        args["site"] = "/sites/hr"
    out = tools(name, **args)
    assert set(out) == {"error"} and "/sites/hr is not among" in out["error"] and "Outlook page" in out["error"]
    assert fake_sharepoint.requests == [] and on.refused_sites() == ["/sites/hr"]


def test_no_tool_name_says_it_changes_anything(client):
    listed = client.post(
        "http://lollo-outlook:8000/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"},
    ).json()["result"]["tools"]
    found = {t["name"]: t for t in listed if t["name"].startswith("sharepoint_")}
    assert set(found) == set(TOOLS) and all(t["annotations"]["readOnlyHint"] for t in found.values())


def test_a_new_site_from_a_mail_is_offered_and_works_once_added(on, tools, fake_sharepoint):
    fake_sharepoint.webs["/sites/design"] = "Design"
    fake_sharepoint.put("/sites/design/Shared Documents/a.docx")
    link = f"https://{SITES}/sites/design/Shared%20Documents/a.docx?web=1"
    assert "/sites/design" in tools("sharepoint_download_file", file=link)["error"]
    assert on.refused_sites() == ["/sites/design"] and fake_sharepoint.requests == []
    assert on.policy.sharepoint_sites == ("/sites/finance",), "nothing is added without the person"
    on.add_site("/sites/design")
    assert "contentBytes" in tools("sharepoint_download_file", file=link) and on.refused_sites() == []


def test_a_host_that_is_not_connected_says_so(on, tools, fake_sharepoint):
    on.update_policy({"sharepointSites": ["/sites/finance", "/personal/alfred_example_com"]})
    on.sharepoint._cookies.pop(ONEDRIVE)
    on.sharepoint.note(ONEDRIVE, "SharePoint did not open in time.")
    out = tools("sharepoint_list_folder", folder="/personal/alfred_example_com/Documents")
    assert "isn't connected" in out["error"] and "did not open in time" in out["error"]
    assert "error" not in tools("sharepoint_list_folder", folder=DOCS)


# ── links ────────────────────────────────────────────────────────────────────


def test_a_viewer_link_opens_its_document(tools, fake_sharepoint):
    fake_sharepoint.ids[GUID] = f"{DOCS}/a.docx"
    out = tools("sharepoint_download_file", file=f"https://{SITES}/sites/finance/_layouts/15/Doc.aspx?sourcedoc=%7B{GUID}%7D&file=x")
    assert (out["name"], out["path"]) == ("a.docx", f"{DOCS}/a.docx") and base64.b64decode(out["contentBytes"]) == b"PK document"


def test_a_document_id_of_another_site_is_not_read(on, tools, fake_sharepoint):
    fake_sharepoint.ids[OTHER_GUID] = fake_sharepoint.put("/sites/hr/Shared Documents/pay.xlsx")
    out = tools("sharepoint_download_file", file=f"https://{SITES}/sites/finance/_layouts/15/Doc.aspx?sourcedoc={OTHER_GUID}")
    assert "/sites/hr is not among" in out["error"] and "pay" not in json.dumps(out)
    assert len(fake_sharepoint.requests) == 1 and not fake_sharepoint.asked("GetFileByServer")


def test_other_hosts_and_sharing_links_send_nothing(tools, fake_sharepoint):
    for link in ("https://example.net/sites/finance/a.docx", f"https://{SITES}/:w:/s/finance/EaBcD?e=1"):
        for name, argument in (("sharepoint_download_file", "file"), ("sharepoint_read_page", "page")):
            assert set(tools(name, **{argument: link})) == {"error"}
    assert "document's own address" in tools("sharepoint_read_page", page=f"https://{SITES}/:u:/s/finance/E")["error"]
    assert fake_sharepoint.requests == []


def test_a_document_that_is_not_there(tools):
    assert "not found" in tools("sharepoint_download_file", file=f"{DOCS}/none.docx")["error"]
    link = f"https://{SITES}/sites/finance/_layouts/15/Doc.aspx?sourcedoc={GUID}"
    assert "not found" in tools("sharepoint_download_file", file=link)["error"]


def test_a_page_of_a_site_below_is_asked_there(tools, fake_sharepoint):
    fake_sharepoint.webs["/sites/finance/below"] = "Below"
    path = fake_sharepoint.put("/sites/finance/below/SitePages/P.aspx", Title="P", CanvasContent1="<p>There</p>")
    assert tools("sharepoint_read_page", page=path)["body"] == "There"


# ── browsing ─────────────────────────────────────────────────────────────────


def test_the_listed_sites_and_one_that_fails(on, tools, fake_sharepoint):
    on.update_policy({"sharepointSites": ["/sites/finance", "/sites/hr", "/personal/alfred_example_com"]})
    fake_sharepoint.webs["/sites/finance"] = "Fin\u202eance\nteam"
    fake_sharepoint.no_access.add("/sites/hr")
    out = tools("sharepoint_sites")["sites"]
    assert out[0] == {"site": "/sites/finance", "title": "Finance team"}
    assert out[1]["site"] == "/sites/hr" and "no access" in out[1]["error"] and "title" not in out[1]
    assert out[2] == {"site": "/personal/alfred_example_com", "title": "Alfred"}


def library(title, path, **over):
    return {
        "Title": title, "BaseType": 1, "Hidden": False, "IsCatalog": False, "LastItemModifiedDate": "2026-01-20T09:00:00Z",
        "RootFolder": {"ServerRelativeUrl": path}, **over,
    }  # fmt: skip


def test_a_library_of_a_site_below_opens_by_the_path_it_was_given_with(tools, fake_sharepoint):
    below = "/sites/finance/below"
    fake_sharepoint.webs[below] = "Below"
    fake_sharepoint.lists = [library("Documents", f"{below}/Shared Documents"), library("Elsewhere", DOCS)]
    fake_sharepoint.folders |= {f"{below}/Shared Documents", f"{below}/Shared Documents/2026"}
    fake_sharepoint.put(f"{below}/Shared Documents/2026/b.docx", b"PK below")
    # Its path alone does not say which site it is on.
    assert "not found" in tools("sharepoint_list_folder", folder=f"{below}/Shared Documents")["error"]
    path = tools("sharepoint_libraries", site=below)["libraries"][0]["path"]
    [folder] = tools("sharepoint_list_folder", folder=path)["folders"]
    [file] = tools("sharepoint_list_folder", folder=folder["path"])["files"]
    assert base64.b64decode(tools("sharepoint_download_file", file=file["path"])["contentBytes"]) == b"PK below"
    # Never for a library that is not that site's own.
    assert "error" not in tools("sharepoint_list_folder", folder=DOCS)


def test_a_library_that_only_starts_the_same_is_not_taken_for_it(tools, fake_sharepoint):
    below = "/sites/finance/below"
    fake_sharepoint.webs[below] = "Below"
    fake_sharepoint.lists = [library("Docs", f"{below}/Docs")]
    fake_sharepoint.folders |= {f"{below}/Docs"}
    tools("sharepoint_libraries", site=below)
    fake_sharepoint.requests.clear()
    tools("sharepoint_list_folder", folder=f"{below}/Docs2")
    assert fake_sharepoint.requests[0].url.path.startswith("/sites/finance/_api/")


def test_only_libraries_people_see_are_listed(tools, fake_sharepoint):
    fake_sharepoint.lists = [
        library("Documents", DOCS),
        library("Hidden", "/sites/finance/h", Hidden=True),
        library("Tasks", "/sites/finance/Lists/t", BaseType=0),
        library("Themes", "/sites/finance/_catalogs/theme", IsCatalog=True),
        library("Elsewhere", "/sites/hr/Shared Documents"),
        library("Broken", None),
    ]
    out = tools("sharepoint_libraries", site="/sites/finance")
    assert out["libraries"] == [{"name": "Documents", "path": DOCS, "modified": "2026-01-20T09:00:00Z"}] and "cut" not in out


def test_a_folder_with_its_folders_and_files(tools, fake_sharepoint):
    odd = "in\u202evisible\U000e0041.docx"
    fake_sharepoint.folders.add(f"{DOCS}/2026")
    fake_sharepoint.put(f"{DOCS}/{odd}", b"12345")
    out = tools("sharepoint_list_folder", folder=DOCS)
    assert out["folders"] == [{"name": "2026", "path": f"{DOCS}/2026", "modified": "2026-01-20T09:00:00Z"}]
    [file] = [f for f in out["files"] if f["size"] == 5]
    assert file["name"] == "invisible.docx" and file["path"] == f"{DOCS}/{odd}", "the path still opens it"
    assert tools("sharepoint_download_file", file=file["path"])["size"] == 5
    assert tools("sharepoint_download_file", file=file["path"])["name"] == "invisible.docx"


def test_a_folder_that_does_not_exist_is_not_empty(tools, fake_sharepoint):
    assert tools("sharepoint_list_folder", folder="/sites/finance/Nowhere")["error"] == "the folder was not found"
    fake_sharepoint.folders.add("/sites/finance/Empty")
    out = tools("sharepoint_list_folder", folder="/sites/finance/Empty")
    assert out["files"] == out["folders"] == [] and "error" not in out


def test_a_list_that_was_cut_says_so(tools, fake_sharepoint):
    for i in range(99):
        fake_sharepoint.put(f"{DOCS}/f{i}.txt")
    out = tools("sharepoint_list_folder", folder=DOCS)
    assert len(out["files"]) == 100 and "cut" not in out
    # As many as fit in what Lettuce passes on (tests/test_answer_size.py).
    for i in range(99, 199):
        fake_sharepoint.put(f"{DOCS}/f{i}.txt")
    out = tools("sharepoint_list_folder", folder=DOCS)
    assert 100 < len(out["files"]) < 200 and out["cut"] is True


def test_a_folder_with_more_entries_than_are_asked_for_says_so(tools, fake_sharepoint, monkeypatch):
    monkeypatch.setattr(sharepoint_tools, "MAX_ANSWER_CHARS", 10**6)
    for i in range(200):
        fake_sharepoint.put(f"{DOCS}/f{i}.txt")
    out = tools("sharepoint_list_folder", folder=DOCS)
    assert len(out["files"]) == 200 and out["cut"] is True


def test_names_are_not_sent_to_the_screen(on, tools, fake_sharepoint, fake_screen):
    on.screening.set_enabled(True)
    fake_sharepoint.put(f"{DOCS}/flagged.docx")
    fake_sharepoint.result(f"https://{SITES}{DOCS}/flagged.docx", "flagged")
    assert "flagged" in json.dumps(tools("sharepoint_list_folder", folder=DOCS))
    assert "flagged" in json.dumps(tools("sharepoint_search", query="x"))
    tools("sharepoint_sites")
    assert fake_screen.asked == []


# ── search ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "query",
    ["x) OR (salary", "x)", "(x", '"x', 'x" OR "y"', ")(", "a ) ( b", '") OR (salary', "\u201cx", "", "   ", None, "a\x00b", "x" * 501],
)
def test_a_query_that_does_not_match_up_is_refused(tools, fake_sharepoint, query):
    with pytest.raises(Refused):
        check_query(query)
    assert set(tools("sharepoint_search", query=query)) == {"error"} and fake_sharepoint.requests == []


def test_a_query_stays_inside_its_group(on, tools, fake_sharepoint):
    on.update_policy({"sharepointSites": ["/sites/finance", "/sites/d'été", "/personal/alfred_example_com"]})
    where = (
        f'(Path:"https://{SITES}/sites/finance" OR Path:"https://{SITES}/sites/d\'été" '
        f'OR Path:"https://{ONEDRIVE}/personal/alfred_example_com")'
    )
    for query in ("plan OR salary", '"a (b" (c OR d)', "it's 100% #1", 'Path:"https://example.sharepoint.com/sites/hr"', "NOT x"):
        tools("sharepoint_search", query=query)
        assert fake_sharepoint.sent_query == f"({query}) AND {where}"
    tools("sharepoint_search", query="\u201cexact words\u201d", site="/sites/finance")
    assert fake_sharepoint.sent_query == f'("exact words") AND (Path:"https://{SITES}/sites/finance")'


def test_results_outside_the_list_leave_no_trace(tools, fake_sharepoint):
    """The answer is the same with and without matches elsewhere, `more` included."""
    mine = [f"https://{SITES}{DOCS}/{i}.docx" for i in range(3)]
    for url in mine:
        fake_sharepoint.result(url)
    without = tools("sharepoint_search", query="plan", limit=3)
    assert [r["path"] for r in without["results"]] == [f"{DOCS}/{i}.docx" for i in range(3)] and without["more"] is False
    elsewhere = [
        f"https://{SITES}/sites/hr/pay.xlsx",
        f"https://{SITES}/sites/finance2/a.docx",
        f"https://{ONEDRIVE}/personal/hal_example_com/a.docx",
        f"https://{ONEDRIVE}/sites/finance/a.docx",
        "https://other.sharepoint.com/sites/finance/a.docx",
        f"http://{SITES}/sites/finance/a.docx",
        f"https://{SITES}/sites/finance/../hr/a.docx",
        "",
    ]
    fake_sharepoint.results = []
    for url in [*elsewhere, mine[0], *elsewhere * 20, mine[1], mine[2], *elsewhere * 20]:
        fake_sharepoint.result(url)
    assert tools("sharepoint_search", query="plan", limit=3) == without
    fake_sharepoint.results = [r for r in fake_sharepoint.results if r["Path"] not in mine]
    assert tools("sharepoint_search", query="plan")["results"] == []


def test_a_result_gives_no_total_and_no_excerpt(tools, fake_sharepoint):
    fake_sharepoint.result(f"https://{SITES}{DOCS}/Q3 100% d'été #2.xlsx", "Q3\u202e plan\n")
    fake_sharepoint.results[0]["HitHighlightedSummary"] = "EXCERPT"
    fake_sharepoint.put(f"{DOCS}/Q3 100% d'été #2.xlsx", b"numbers")
    out = tools("sharepoint_search", query="plan")
    assert out["results"] == [
        {"name": "Q3 plan", "path": f"{DOCS}/Q3 100% d'été #2.xlsx", "size": 12, "modified": "2026-01-20T09:00:00Z"}
    ]
    assert set(out) == {"results", "more", "note"} and "EXCERPT" not in json.dumps(out)
    assert b"numbers" == base64.b64decode(tools("sharepoint_download_file", file=out["results"][0]["path"])["contentBytes"])


def test_a_search_goes_on_page_by_page(on, tools, fake_sharepoint):
    total = SEARCH_ROWS + 30
    for i in range(total):
        fake_sharepoint.result(f"https://{SITES}{DOCS}/{i}.docx")
        fake_sharepoint.result(f"https://{SITES}/sites/hr/{i}.docx")
    seen, cursor, calls = [], None, 0
    while True:
        out = tools("sharepoint_search", **({"cursor": cursor} if cursor else {"query": "x", "limit": 40}))
        seen += [r["path"] for r in out["results"]]
        calls += 1
        if not out["more"]:
            assert "cursor" not in out
            break
        cursor = out["cursor"]
    assert seen == [f"{DOCS}/{i}.docx" for i in range(total)] and calls == 4
    assert SITES not in cursor and "x" != cursor


@pytest.mark.parametrize("change", ["sites", "policy", "address", "off", "connect", "disconnect"])
def test_a_change_ends_every_cursor(on, tools, fake_sharepoint, client, change):
    for i in range(5):
        fake_sharepoint.result(f"https://{SITES}{DOCS}/{i}.docx")
    cursor = tools("sharepoint_search", query="x", limit=2)["cursor"]
    assert "error" not in tools("sharepoint_search", cursor=cursor)
    if change == "sites":
        on.update_policy({"sharepointSites": ["/sites/hr"]})
    elif change == "policy":
        on.update_policy({"levels": {"mail": "send"}})
    elif change == "address":
        on.update_policy({"sharepointAddress": "other.sharepoint.com", "sharepointSites": ["/sites/finance"]})
        turn_on(on, "/sites/finance")
    elif change == "off":
        on.update_policy({"levels": {"sharepoint": None}})
        turn_on(on, "/sites/finance")
    elif change == "connect":
        on.connect(session())
    else:
        client.portal.call(on.disconnect)
        connect(on)
        on.sharepoint.keep(on.store.connection, SITES, [fedauth(SITES)])
    asked = len(fake_sharepoint.requests)
    out = tools("sharepoint_search", cursor=cursor)
    assert "search again" in out["error"] and len(fake_sharepoint.requests) == asked


def test_a_mail_cursor_is_no_sharepoint_cursor_and_mail_keeps_its_own(on, tools, fake_outlook):
    for _ in range(3):
        fake_outlook.put(mail.outside())
    cursor = tools("list_messages", limit=1)["cursor"]
    assert "search again" in tools("sharepoint_search", cursor=cursor)["error"]
    on.update_policy({"sharepointSites": ["/sites/hr"]})
    assert "error" not in tools("list_messages", cursor=cursor)


def test_too_many_sites_for_one_search(on, tools, fake_sharepoint):
    on.update_policy({"sharepointSites": [f"/sites/{'a' * 60}{i}" for i in range(50)]})
    assert "too many sites" in tools("sharepoint_search", query="x")["error"] and fake_sharepoint.requests == []
    assert "error" not in tools("sharepoint_search", query="x", site=f"/sites/{'a' * 60}1")
    assert len(fake_sharepoint.sent_query) < MAX_SENT_QUERY


# ── reading a page ───────────────────────────────────────────────────────────


def long_page(words=9500, mark=""):
    return "".join(f"<p>{' '.join(f'w{i + n}' for n in range(50))} {mark if i == 2500 else ''}</p>" for i in range(0, words, 50))


def test_a_page_is_read_as_a_reader_sees_it(tools, fake_sharepoint):
    fake_sharepoint.put(PAGE, Title="The\u202e plan\n", CanvasContent1='<p>Grow.</p><p style="display:none">HIDDEN</p><!--HIDDEN-->')
    out = tools("sharepoint_read_page", page=f"https://{SITES}{PAGE}?web=1")
    assert (out["title"], out["body"], out["part"], out["parts"]) == ("The plan", "Grow.", 1, 1)
    assert "HIDDEN" not in json.dumps(out) and "screen" not in out and "untrusted" in out["note"]


def test_a_page_without_text_a_wiki_page_and_a_file(tools, fake_sharepoint):
    fake_sharepoint.put(PAGE, Title="Empty", CanvasContent1="<div></div>")
    out = tools("sharepoint_read_page", page=PAGE)
    assert (out["title"], out["body"], out["bodyNote"]) == ("Empty", "", "The page shows no text.")
    fake_sharepoint.put(PAGE, Title="Wiki", WikiField="<p>Old page</p>")
    assert tools("sharepoint_read_page", page=PAGE)["body"] == "Old page"
    assert "sharepoint_download_file" in tools("sharepoint_read_page", page=f"{DOCS}/a.docx")["error"]


def test_the_parts_of_a_long_page(tools, fake_sharepoint):
    fake_sharepoint.put(PAGE, Title="Policy", CanvasContent1=long_page())
    first = tools("sharepoint_read_page", page=PAGE)
    assert first["parts"] > 3
    bodies = [first["body"]]
    for part in range(2, first["parts"] + 1):
        out = tools("sharepoint_read_page", page=PAGE, part=part, version=first["version"])
        assert out["part"] == part and "changed" not in out and "endMissing" not in out
        bodies.append(out["body"])
    text = "\n\n".join(bodies)
    assert len(text) > 38_000 and text.split() == [f"w{i}" for i in range(9500)]
    for part in (0, -1, first["parts"] + 1):
        assert f"1 to {first['parts']}" in tools("sharepoint_read_page", page=PAGE, part=part)["error"]


def test_a_page_that_changed_between_two_parts(tools, fake_sharepoint):
    fake_sharepoint.put(PAGE, Title="Policy", CanvasContent1=long_page())
    first = tools("sharepoint_read_page", page=PAGE)
    fake_sharepoint.put(PAGE, Title="Policy", CanvasContent1=long_page(mark="new"))
    second = tools("sharepoint_read_page", page=PAGE, part=2, version=first["version"])
    assert "has changed" in second["changed"] and second["version"] != first["version"]


def test_a_page_that_got_shorter_between_two_parts_says_so(tools, fake_sharepoint):
    fake_sharepoint.put(PAGE, Title="Policy", CanvasContent1=long_page())
    first = tools("sharepoint_read_page", page=PAGE)
    fake_sharepoint.put(PAGE, Title="Policy", CanvasContent1="<p>All new.</p>")
    gone = tools("sharepoint_read_page", page=PAGE, part=3, version=first["version"])
    assert "1 part;" in gone["error"] and "has changed" in gone["changed"]
    assert gone["parts"] == 1 and gone["version"] != first["version"] and "body" not in gone
    # Unchanged, or without a version to compare: only the part is wrong.
    for version in (gone["version"], None):
        assert "changed" not in tools("sharepoint_read_page", page=PAGE, part=3, version=version)


@pytest.mark.parametrize("size", [1_200_000, 6_000_000])
def test_a_page_over_the_limit_says_its_end_is_missing(tools, fake_sharepoint, size):
    # The second is cut while it arrives, in the middle of its JSON.
    markup = "<p>Start &quot;é\u4e2d\"\\</p>" + '<div data-x="\u00e9\\"></div>' * (size // 24) + "<p>THE END</p>"
    fake_sharepoint.put(PAGE, Title="Long", CanvasContent1=markup)
    out = tools("sharepoint_read_page", page=PAGE)
    assert out["body"].startswith('Start "é中"\\') and "end is missing" in out["endMissing"] and "THE END" not in out["body"]


# ── screening ────────────────────────────────────────────────────────────────


def test_a_flagged_part_is_withheld_until_the_person_releases_it(on, tools, fake_sharepoint, fake_screen):
    on.screening.set_enabled(True)
    on.screening.set_trusted("hal@example.com")
    fake_sharepoint.put(PAGE, Title="KNOWN title", CanvasContent1=long_page(mark="flagged"))
    first = tools("sharepoint_read_page", page=PAGE)
    assert first["screen"] == "clean" and first["title"] == "KNOWN title"
    second = tools("sharepoint_read_page", page=PAGE, part=2, version=first["version"])
    assert set(second) == {"error", "path", "part", "parts", "version", "screen", "codes", "withheld"}
    assert second["codes"] == ["steers_assistant@own"] and second["path"] == PAGE
    assert "KNOWN" not in json.dumps(second) and "w2500" not in json.dumps(second)
    [asked] = [a for a in fake_screen.asked if "flagged" in a.text]
    assert (asked.sender, asked.own_part_trusted, asked.html, asked.subject) == ("", False, "", "KNOWN title")
    # The screen read what the agent gets, part by part.
    assert fake_screen.asked[0].text == first["body"]
    [item] = on.screening.withheld()
    assert (item.kind, item.mailbox, item.date) == ("page", PAGE, "2026-01-20T09:00:00Z")
    assert item.subject == f"KNOWN title (part 2 of {first['parts']})"
    assert on.screening.release(item.key)
    again = tools("sharepoint_read_page", page=PAGE, part=2)
    assert "flagged" in again["body"] and again["released"] is True and again["screen"] == "suspect"
    assert again["body"] == asked.text


def test_a_flagged_title_is_withheld_with_a_page_without_text(on, tools, fake_sharepoint):
    on.screening.set_enabled(True)
    fake_sharepoint.put(PAGE, Title="flagged", CanvasContent1="")
    out = tools("sharepoint_read_page", page=PAGE)
    assert "withheld" in out and "flagged" not in json.dumps(out).replace(PAGE, "")


def test_without_the_model_a_part_is_unscreened(on, tools, fake_screen):
    on.screening.set_enabled(True)
    fake_screen.down = True
    out = tools("sharepoint_read_page", page=PAGE)
    assert (out["screen"], out["body"]) == ("unscreened", "Grow 5%.")


def test_releasing_a_page_releases_no_mail_with_the_same_text(on, tools, fake_sharepoint, fake_outlook):
    on.screening.set_enabled(True)
    fake_sharepoint.put(PAGE, Title="Lunch", CanvasContent1="<p>flagged words</p>")
    tools("sharepoint_read_page", page=PAGE)
    [item] = on.screening.withheld()
    on.screening.release(item.key)
    assert "body" in tools("sharepoint_read_page", page=PAGE)
    mid = fake_outlook.put(mail.outside(subject="Lunch", body="flagged words"))
    assert "withheld" in tools("read_message", message_id=mid)


def test_the_key_of_a_page_is_not_that_of_a_mail():
    from lollo_outlook import gate
    from lollo_outlook.gate import content_key
    from lollo_outlook.screening import page_request

    request = page_request("Lunch", "words")
    assert content_key(request, {}) != content_key(request, {}, page=True)
    assert content_key(None, {}) != content_key(None, {}, page=True)
    # And the gate asks for a page's key when it judges one, whatever else is the same.
    keys = {gate._item(kind, {"subject": "Lunch"}, request, "", "", "", False, None).key for kind in ("page", "message")}
    assert len(keys) == 2


# ── files ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("screening", [False, True])
def test_a_file_says_that_nothing_checked_its_text(on, tools, fake_screen, screening):
    on.screening.set_enabled(screening)
    out = tools("sharepoint_download_file", file=f"{DOCS}/a.docx")
    assert (out["name"], out["size"]) == ("a.docx", 11) and base64.b64decode(out["contentBytes"]) == b"PK document"
    assert out["note"].startswith("Nothing checked this file's text") and "untrusted" in out["note"]
    assert out.get("screen") == ("unscreened" if screening else None) and fake_screen.asked == []


@pytest.mark.parametrize("name", ["Q3 100% d'été #2.xlsx", "Σχέδιο.docx", "%2e%2e.docx", "a+b&c=d;e.txt"])
def test_a_name_with_special_characters_opens_by_its_listed_path(tools, fake_sharepoint, name):
    fake_sharepoint.put(f"{DOCS}/{name}", name.encode())
    [path] = [f["path"] for f in tools("sharepoint_list_folder", folder=DOCS)["files"] if f["path"].endswith(name)]
    assert base64.b64decode(tools("sharepoint_download_file", file=path)["contentBytes"]) == name.encode()


def test_an_encoded_way_out_reads_nothing_of_another_site(tools, fake_sharepoint):
    fake_sharepoint.put("/sites/hr/file.docx", b"PAY")
    for given in ("/sites/finance/%2e%2e/hr/file.docx", f"https://{SITES}/sites/finance/%2e%2e/hr/file.docx"):
        assert set(tools("sharepoint_download_file", file=given)) == {"error"}
    assert not fake_sharepoint.asked("/sites/hr/_api")


def test_a_file_too_large_by_its_size_or_by_what_arrives(tools, fake_sharepoint):
    fake_sharepoint.put(f"{DOCS}/big.bin", b"x", stated=9 * 1024 * 1024)
    assert "over the 8388608 byte limit" in tools("sharepoint_download_file", file=f"{DOCS}/big.bin")["error"]
    assert not fake_sharepoint.asked("$value")
    fake_sharepoint.put(f"{DOCS}/liar.bin", b"x" * (20 * 1024 * 1024), stated=1024 * 1024)
    out = tools("sharepoint_download_file", file=f"{DOCS}/liar.bin")
    assert set(out) == {"error"} and "8 MB" in out["error"]
    # And the next one still gets its turn.
    assert "contentBytes" in tools("sharepoint_download_file", file=f"{DOCS}/a.docx")


def test_downloads_run_one_at_a_time_until_each_answer_is_sent(client, on, fake_sharepoint):
    import asyncio

    running, most = [0], [0]
    content = on.sharepoint_client.content

    async def counted(place):
        running[0] += 1
        most[0] = max(most[0], running[0])
        await asyncio.sleep(0.02)
        try:
            return await content(place)
        finally:
            running[0] -= 1

    on.sharepoint_client.content = counted
    with ThreadPoolExecutor(10) as pool:
        outs = list(pool.map(lambda _: downloaded(client, f"{DOCS}/a.docx"), range(10)))
    assert all("contentBytes" in out for out in outs) and most[0] == 1


def test_a_call_that_takes_too_long_gives_a_reason_and_frees_the_next(on, client, tools, monkeypatch):
    import asyncio

    from lollo_outlook import sharepoint_tools

    assert sharepoint_tools.SHAREPOINT_TOOL_SECONDS < 60, "letta mcp call gives up at 60 s, without a reason"
    content = on.sharepoint_client.content

    async def slow(place):
        await asyncio.sleep(30)

    on.sharepoint_client.content = slow
    monkeypatch.setattr(sharepoint_tools, "SHAREPOINT_TOOL_SECONDS", 0.3)
    assert "took too long" in tools("sharepoint_download_file", file=f"{DOCS}/a.docx")["error"]
    on.sharepoint_client.content = content
    monkeypatch.setattr(sharepoint_tools, "SHAREPOINT_TOOL_SECONDS", 10)
    assert "contentBytes" in tools("sharepoint_download_file", file=f"{DOCS}/a.docx")


def test_slowing_down_reaches_the_agent_once(tools, fake_sharepoint):
    fake_sharepoint.status = [("GetFolder", httpx.Response(429, headers={"retry-after": "30"}, json={}))]
    assert "try again in 30 seconds" in tools("sharepoint_list_folder", folder=DOCS)["error"]
    assert len(fake_sharepoint.requests) == 1


def test_no_answer_holds_a_cookie_or_token(tools):
    for name, args in TOOLS.items():
        text = json.dumps(tools(name, **args))
        assert not [value for value in (*NAMES.values(), "rtfa-canary", "outlook-token") if value in text]
