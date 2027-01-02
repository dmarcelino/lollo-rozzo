import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest

from lollo_outlook.outlook_client import OutlookError, from_api, parse_headers, to_api
from lollo_outlook.tokens import LostAccess, SessionStore

from .conftest import COOKIE, EMAIL, RENEWED, TOKEN, connect, session
from .mail import outside

pytestmark = pytest.mark.anyio


async def test_call_without_session_raises(service):
    with pytest.raises(LostAccess):
        await service.client.list_folders()


async def test_every_call_carries_the_token_the_anchor_and_outlooks_cookies(service, fake_outlook):
    connect(service)
    await service.client.list_folders()
    await service.client.list_messages(None, 5, mailbox="team@example.com")
    own, shared = fake_outlook.requests
    assert str(own.url).startswith("https://outlook.office.com/api/v2.0/me/MailFolders")
    assert own.headers["authorization"] == f"Bearer {TOKEN}"
    assert own.headers["x-anchormailbox"] == "PUID:oid-1@tid-1"
    # Only Outlook's own cookies: Microsoft's sign-in cookies stay in the sign-in.
    assert own.headers["cookie"] == f"OutlookSession={COOKIE}"
    assert shared.url.raw_path.startswith(b"/api/v2.0/users/team%40example.com/messages?")
    assert shared.headers["x-anchormailbox"] == "SMTP:team@example.com"


async def test_the_client_never_uses_a_proxy(service):
    from lollo_outlook.outlook_client import OutlookClient

    assert OutlookClient(service._settings, service.store)._http._trust_env is False


async def test_renewal_when_near_expiry(service, fake_outlook):
    connect(service, expires_in=10)  # inside the renewal window
    await service.client.list_folders()
    assert fake_outlook.renewals == 1
    assert fake_outlook.requests[-1].headers["authorization"] == f"Bearer {RENEWED}"


async def test_no_renewal_when_fresh(service, fake_outlook):
    connect(service, expires_in=100000)
    await service.client.list_folders()
    assert fake_outlook.renewals == 0


async def test_a_refusal_renews_once_and_then_asks_for_a_sign_in(service, fake_outlook):
    connect(service)
    fake_outlook.status[("GET", "/MailFolders")] = 401
    with pytest.raises(LostAccess) as raised:
        await service.client.list_folders()
    assert fake_outlook.renewals == 1 and len(fake_outlook.requests) == 2
    assert "sign in again" in str(raised.value)


async def test_without_a_sign_in_browser_a_late_token_is_lost_access(service):
    connect(service, expires_in=10)
    service.client._renewer = None
    with pytest.raises(LostAccess):
        await service.client.list_folders()


async def test_error_text_is_short_and_safe(service, fake_outlook):
    connect(service)
    fake_outlook.status[("GET", "/MailFolders")] = 403
    with pytest.raises(OutlookError) as exc:
        await service.client.list_folders()
    assert exc.value.status == 403 and "fake 403" in str(exc.value)


@pytest.mark.parametrize(
    "link",
    [
        "https://evil.example.com/api/v2.0/me/messages?$skip=10",
        "http://outlook.office.com/api/v2.0/me/messages?$skip=10",
        "https://outlook.office.com:8443/api/v2.0/me/messages",
        "https://outlook.office.com.evil.example.com/api/v2.0/me/messages",
    ],
)
async def test_a_next_link_to_another_host_is_not_followed(service, fake_outlook, link):
    connect(service)
    fake_outlook.next_link = link
    with pytest.raises(OutlookError):
        await service.client.calendar_view_all("2026-01-20T00:00:00", "2026-01-21T00:00:00", 100)
    assert all(r.url.host == "outlook.office.com" and r.url.scheme == "https" for r in fake_outlook.requests)
    assert len(fake_outlook.requests) == 1


async def test_a_next_link_on_outlooks_host_is_followed(service, fake_outlook):
    connect(service)
    fake_outlook.next_link = "https://outlook.office.com/api/v2.0/me/calendarview?$skip=1"
    events = await service.client.calendar_view_all("2026-01-20T00:00:00", "2026-01-21T00:00:00", 100)
    assert len(events) == 2 and fake_outlook.requests[-1].url.params["$skip"] == "1"


NEXT = "https://outlook.office.com/api/v2.0/me/MailFolders/inbox/messages?%24top=2&%24skip=2&%24filter=x%20ge%20y"


@pytest.mark.parametrize(
    ("mailbox", "anchor"), [(None, "PUID:oid-1@tid-1"), ("team@example.com", "SMTP:team@example.com")]
)
async def test_a_page_is_asked_for_by_its_link_unchanged(service, fake_outlook, mailbox, anchor):
    connect(service)
    page = await service.client.next_messages(NEXT, mailbox)
    [request] = fake_outlook.requests
    assert str(request.url) == NEXT and request.headers["x-anchormailbox"] == anchor
    assert page["value"][0]["subject"] == "Hello" and "internetMessageHeaders" not in page["value"][0]


async def test_a_pages_headers_are_mapped_when_asked_for(service, fake_outlook):
    connect(service)
    for _ in range(3):
        fake_outlook.put(outside())
    first = await service.client.list_messages("inbox", 2, headers=True)
    then = await service.client.next_messages(first["@odata.nextLink"], headers=True)
    [row] = then["value"]
    assert [h["name"] for h in row["internetMessageHeaders"]][0] == "X-MS-Exchange-Organization-AuthAs"
    assert "singleValueExtendedProperties" not in row


async def test_a_page_on_another_host_is_refused_without_a_request(service, fake_outlook):
    connect(service)
    for link in ("https://evil.example.com/api/v2.0/me/messages", "http://outlook.office.com/api/v2.0/me/messages"):
        with pytest.raises(OutlookError):
            await service.client.next_messages(link)
    assert not fake_outlook.requests


@pytest.mark.parametrize("ask", ["list", "search"])
async def test_the_fake_serves_what_its_next_link_names(service, fake_outlook, ask):
    connect(service)
    for _ in range(250):
        fake_outlook.put(outside())
    client = service.client
    page = await (client.list_messages("inbox", 100) if ask == "list" else client.search_messages("Lunch", 100))
    pages = [page]
    while link := pages[-1].get("@odata.nextLink"):
        pages.append(await client.next_messages(link))
    assert [len(p["value"]) for p in pages] == [100, 100, 50]
    assert len({m["id"] for p in pages for m in p["value"]}) == 250
    first, *rest = (dict(r.url.params) for r in fake_outlook.requests)
    assert rest == [{**first, "$skip": "100"}, {**first, "$skip": "200"}]


async def test_the_default_task_list_is_the_default_folder_not_the_first(service, fake_outlook):
    connect(service)
    fake_outlook.task_lists = [
        {"id": "mine", "name": "Garden", "isDefaultFolder": False},
        {"id": "list1", "name": "Tasks", "isDefaultFolder": True},
    ]
    assert await service.client.default_task_list() == "list1"
    lists = (await service.client.list_task_lists())["value"]
    assert lists == [
        {"id": "mine", "displayName": "Garden", "wellknownListName": "none"},
        {"id": "list1", "displayName": "Tasks", "wellknownListName": "defaultList"},
    ]


async def test_tasks_come_back_under_to_dos_names_and_go_out_under_outlooks(service, fake_outlook):
    connect(service)
    fake_outlook.task = {"title": "Pay", "status": "completed", "body": {"contentType": "html", "content": "<p>x</p>"}}
    task = await service.client.get_task("list1", "t1")
    assert (task["title"], task["status"], task["body"]["contentType"]) == ("Pay", "completed", "html")
    await service.client.create_task("list1", {"title": "New", "body": {"contentType": "text", "content": "b"}})
    await service.client.update_task("list1", "t1", {"status": "completed"})
    [made] = fake_outlook.calls("POST", "/taskfolders/list1/tasks")
    assert httpx.Response(200, content=made.content).json() == {"Subject": "New", "Body": {"ContentType": "Text", "Content": "b"}}
    [patched] = fake_outlook.calls("PATCH", "/me/tasks/t1")
    assert httpx.Response(200, content=patched.content).json() == {"Status": "Completed"}


async def test_the_fake_mailbox_answers_as_v2_documents(service, fake_outlook):
    connect(service)
    mid = fake_outlook.put(outside())
    plain = await service.client.get_message(mid)
    assert "internetMessageHeaders" not in plain and plain["from"]["emailAddress"]["address"] == "hal@example.com"
    assert plain["body"]["contentType"] == "html"
    full = await service.client.get_message(mid, headers=True)
    assert [h["name"] for h in full["internetMessageHeaders"]] == [
        "X-MS-Exchange-Organization-AuthAs",
        "Authentication-Results",
        "Received",
    ]
    assert "singleValueExtendedProperties" not in full
    await service.client.move_message(mid, "archive")
    with pytest.raises(OutlookError):
        await service.client.get_message(mid)
    [row] = (await service.client.list_messages("archive", 10))["value"]
    assert row["id"] != mid and row["subject"] == "Lunch"


CALLS = [
    ("list_folders", (), "GET", "/me/MailFolders"),
    ("list_messages", ("inbox", 5), "GET", "/me/MailFolders/inbox/messages"),
    ("list_messages", (None, 5), "GET", "/me/messages"),
    ("search_messages", ("x", 5), "GET", "/me/messages"),
    ("get_message", ("m1",), "GET", "/me/messages/m1"),
    ("attachment_names", ("m1",), "GET", "/me/messages/m1/attachments"),
    ("list_attachments", ("m1",), "GET", "/me/messages/m1/attachments"),
    ("attachment_size", ("m1", "a1"), "GET", "/me/messages/m1/attachments/a1"),
    ("get_attachment", ("m1", "a1"), "GET", "/me/messages/m1/attachments/a1"),
    ("patch_message", ("m1", {"isRead": True}), "PATCH", "/me/messages/m1"),
    ("move_message", ("m1", "archive"), "POST", "/me/messages/m1/move"),
    ("create_draft", ({"subject": "s"},), "POST", "/me/messages"),
    ("create_reply_draft", ("m1", False, "c"), "POST", "/me/messages/m1/createreply"),
    ("create_reply_draft", ("m1", True, "c"), "POST", "/me/messages/m1/createreplyall"),
    ("create_forward_draft", ("m1", [], "c"), "POST", "/me/messages/m1/createforward"),
    ("send_draft", ("m1",), "POST", "/me/messages/m1/send"),
    ("calendar_view", ("2026-01-20T00:00:00", "2026-01-21T00:00:00", 5), "GET", "/me/calendarview"),
    ("get_event", ("e1",), "GET", "/me/events/e1"),
    ("create_event", ({"subject": "s"},), "POST", "/me/events"),
    ("update_event", ("e1", {"subject": "s"}), "PATCH", "/me/events/e1"),
    ("delete_event", ("e1",), "DELETE", "/me/events/e1"),
    ("respond_event", ("e1", "tentativelyAccept", "c"), "POST", "/me/events/e1/tentativelyaccept"),
    ("list_task_lists", (), "GET", "/me/taskfolders"),
    ("list_tasks", ("list1", 5), "GET", "/me/taskfolders/list1/tasks"),
    ("get_task", ("list1", "t1"), "GET", "/me/tasks/t1"),
    ("create_task", ("list1", {"title": "t"}), "POST", "/me/taskfolders/list1/tasks"),
    ("update_task", ("list1", "t1", {"title": "t"}), "PATCH", "/me/tasks/t1"),
    ("delete_task", ("list1", "t1"), "DELETE", "/me/tasks/t1"),
]


@pytest.mark.parametrize(("method", "args", "verb", "path"), CALLS, ids=[f"{c[0]}-{i}" for i, c in enumerate(CALLS)])
async def test_each_method_calls_its_v2_path(service, fake_outlook, method, args, verb, path):
    connect(service)
    await getattr(service.client, method)(*args)
    request = fake_outlook.requests[-1]
    assert (request.method, request.url.path) == (verb, "/api/v2.0" + path)
    assert request.headers["authorization"] == f"Bearer {TOKEN}" and request.headers["x-anchormailbox"]


async def test_queries_name_v2s_fields(service, fake_outlook):
    connect(service)
    await service.client.list_messages("inbox", 5, headers=True)
    await service.client.search_messages('a" OR \\b', 5)
    await service.client.calendar_view("2026-01-20T00:00:00", "2026-01-21T00:00:00", 5)
    listed, searched, view = (r.url.params for r in fake_outlook.requests)
    assert listed["$orderby"] == "ReceivedDateTime desc" and "0x007D" in listed["$expand"]
    assert searched["$search"] == '"a  OR  b"' and "$expand" not in searched
    assert (view["startDateTime"], view["$orderby"]) == ("2026-01-20T00:00:00", "Start/DateTime")


def test_headers_are_unfolded_in_the_order_written():
    block = "Received: from a\r\n\tby b\r\nAuthentication-Results: dmarc=pass\r\n header.from=x\r\nbad line\r\n: no name\r\n\r\nBody: not a header"
    assert parse_headers(block) == [
        {"name": "Received", "value": "from a by b"},
        {"name": "Authentication-Results", "value": "dmarc=pass header.from=x"},
    ]
    for odd in (None, 3, "", "\r\n"):
        assert parse_headers(odd) == []


def test_names_are_converted_at_the_edge_and_odata_is_left_alone():
    got = from_api(
        {
            "@odata.nextLink": "x",
            "Id": "1",
            "IsRead": False,
            "Flag": {"FlagStatus": "Flagged"},
            "Body": {"ContentType": "HTML", "Content": "Keep Case"},
            "Attendees": [{"Type": "Required", "EmailAddress": {"Address": "Hal@Example.com"}}],
            "Value": [{"@odata.type": "#Microsoft.OutlookServices.FileAttachment", "Name": "A.pdf"}],
        }
    )
    assert got == {
        "@odata.nextLink": "x",
        "id": "1",
        "isRead": False,
        "flag": {"flagStatus": "flagged"},
        "body": {"contentType": "html", "content": "Keep Case"},
        "attendees": [{"type": "required", "emailAddress": {"address": "Hal@Example.com"}}],
        "value": [{"@odata.type": "#microsoft.graph.fileAttachment", "name": "A.pdf"}],
    }
    assert to_api({"isRead": True, "flag": {"flagStatus": "complete"}, "body": {"contentType": "text", "content": "x"}}) == {
        "IsRead": True,
        "Flag": {"FlagStatus": "Complete"},
        "Body": {"ContentType": "Text", "Content": "x"},
    }


# -- switching accounts while a request is under way -------------------------


@pytest.mark.parametrize("between", ["another account", "disconnected", "the same account again"])
async def test_a_renewal_never_lands_on_a_later_connection(service, settings, fake_outlook, between):
    connect(service, expires_in=10)

    async def renew(connection):
        # The person changes the connection while the sign-in browser renews.
        if between == "disconnected":
            service.store.disconnect()
        elif between == "another account":
            service.store.set(session(token="token-b-1234567890", account="hal@example.com", oid="oid-2"))
        else:
            service.store.set(session(token="token-b-1234567890"))
        service.store.apply_renewal(connection, session(token=RENEWED))

    service.client.use_renewer(renew)
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    assert fake_outlook.requests == []  # nothing went to a mailbox
    for store in (service.store, SessionStore(settings)):  # in memory and on disk
        if between == "disconnected":
            assert store.session is None
        else:
            assert store.session.token == "token-b-1234567890"


async def test_a_renewal_that_comes_back_as_another_account_is_refused(service):
    connect(service)
    with pytest.raises(LostAccess):
        service.store.apply_renewal(service.store.connection, session(oid="oid-2", account="hal@example.com"))
    assert service.store.session.token == TOKEN


async def test_a_refused_request_is_not_repeated_in_another_mailbox(service, fake_outlook):
    connect(service)
    tokens = []

    def handler(request):
        tokens.append(request.headers.get("authorization"))
        service.store.set(replace(service.store.session, token="token-b-1234567890", account="hal@example.com", oid="oid-2"))
        return httpx.Response(401, json={})

    service.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    assert tokens == [f"Bearer {TOKEN}"] and fake_outlook.renewals == 0


async def test_two_calls_that_need_a_renewal_both_succeed(service, fake_outlook):
    connect(service, expires_in=10)
    await asyncio.gather(service.client.list_folders(), service.client.list_folders())  # neither raises
    assert service.store.session.token == RENEWED and EMAIL == service.store.account


DEC_1 = datetime(2026, 12, 1, tzinfo=UTC)
JAN_1 = datetime(2027, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("since", "before", "expected"),
    [
        (DEC_1, JAN_1, "ReceivedDateTime ge 2026-12-01T00:00:00Z and ReceivedDateTime lt 2027-01-01T00:00:00Z"),
        (DEC_1, None, "ReceivedDateTime ge 2026-12-01T00:00:00Z"),
        (None, JAN_1, "ReceivedDateTime lt 2027-01-01T00:00:00Z"),
        (None, None, None),
    ],
    ids=["both", "since", "before", "neither"],
)
@pytest.mark.parametrize("mailbox", [None, "team@example.com"], ids=["own", "shared"])
async def test_a_received_range_is_sent_as_a_filter_beside_the_order(
    service, fake_outlook, since, before, expected, mailbox
):
    connect(service)
    await service.client.list_messages("inbox", 5, mailbox=mailbox, since=since, before=before)
    [request] = fake_outlook.requests
    root = "/users/team%40example.com" if mailbox else "/me"
    assert request.url.raw_path.startswith(f"/api/v2.0{root}/MailFolders/inbox/messages?".encode())
    assert request.url.params.get("$filter") == expected
    assert request.url.params["$orderby"] == "ReceivedDateTime desc"


async def test_a_range_is_written_in_utc_to_the_second(service, fake_outlook):
    connect(service)
    plus_one = timezone(timedelta(hours=1))
    since, before = datetime(2026, 12, 1, tzinfo=plus_one), datetime(5, 1, 2, 3, 4, 5)
    await service.client.list_messages(None, 5, since=since, before=before)
    assert fake_outlook.requests[0].url.params["$filter"] == (
        "ReceivedDateTime ge 2026-11-30T23:00:00Z and ReceivedDateTime lt 0005-01-02T03:04:05Z"
    )
