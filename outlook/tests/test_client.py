import asyncio
import time
from dataclasses import replace

import httpx
import pytest

from lollo_outlook.outlook_client import OutlookError
from lollo_outlook.tokens import ConnectError, LostAccess, SessionStore

from .conftest import EMAIL, connect
from .mail import outside

pytestmark = pytest.mark.anyio

PAYLOAD = {
    "refreshToken": "refresh-token-def-123456",
    "account": EMAIL,
    "clientId": "office-foci-client-id",
    "tokenEndpoint": "https://login.microsoftonline.com/organizations/oauth2/v2.0/token",
}


async def test_call_without_session_raises(service):
    with pytest.raises(LostAccess):
        await service.client.list_folders()


async def test_connect_redeems_refresh_token_for_graph(service, fake_outlook):
    await service.connect(PAYLOAD)
    # The refresh token was redeemed (token endpoint hit) and a Graph token stored.
    assert fake_outlook.refreshes == 1
    assert service.store.session is not None
    assert service.store.session.access_token == "graph-access-token-xyz"
    assert service.store.account == EMAIL


async def test_connect_rejects_a_payload_with_no_refresh_token(service):
    with pytest.raises(ConnectError):
        await service.connect({"account": EMAIL, "clientId": "x", "tokenEndpoint": "https://login.microsoftonline.com/o/token"})


async def test_connect_surfaces_a_tenant_refusal(settings):
    from lollo_outlook.service import Service

    def refuse(request):
        if "login.microsoftonline.com" in request.url.host:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "AADSTS53003 blocked by Conditional Access"})
        return httpx.Response(200, json={})

    svc = Service(settings, http=httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    with pytest.raises(LostAccess):
        await svc.connect(PAYLOAD)
    assert svc.store.session is None  # nothing stored on refusal


async def test_refresh_when_near_expiry(service, fake_outlook):
    connect(service, expires_in=10)  # inside the refresh window
    await service.client.list_folders()
    assert fake_outlook.refreshes == 1


async def test_no_refresh_when_fresh(service, fake_outlook):
    connect(service, expires_in=100000)
    await service.client.list_folders()
    assert fake_outlook.refreshes == 0


async def test_graph_error_text_is_short_and_safe(service):
    connect(service)

    def handler(request):
        return httpx.Response(403, json={"error": {"code": "ErrorAccessDenied", "message": "No can do"}})

    service.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(OutlookError) as exc:
        await service.client.list_folders()
    assert exc.value.status == 403
    assert "No can do" in str(exc.value)


async def test_the_default_task_list_is_found_by_name_not_by_place(service, fake_outlook):
    connect(service)
    fake_outlook.task_lists = [
        {"id": "flagged", "displayName": "Flagged email", "wellknownListName": "flaggedEmails"},
        {"id": "mine", "displayName": "Garden", "wellknownListName": "none"},
        {"id": "list1", "displayName": "Tasks", "wellknownListName": "defaultList"},
    ]
    assert await service.client.default_task_list() == "list1"


async def test_the_fake_mailbox_answers_as_graph_documents(service, fake_outlook):
    connect(service)
    mid = fake_outlook.put(outside())
    assert "internetMessageHeaders" not in await service.client.get_message(mid)
    await service.client.move_message(mid, "archive")
    with pytest.raises(OutlookError):
        await service.client.get_message(mid)
    [row] = (await service.client.list_messages("archive", 10))["value"]
    assert row["id"] != mid and row["subject"] == "Lunch"


# -- switching accounts while a request is under way -------------------------


def other_account(service, session) -> None:
    service.store.set(replace(session, access_token="token-b", refresh_token="refresh-b-123456", account="hal@example.com", expires_at=time.time() + 3600))


def answering(service, handler) -> None:
    service.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("between", ["another account", "disconnected", "disconnected, then another", "the same account again"])
async def test_a_refresh_never_lands_on_a_later_connection(service, settings, between):
    connect(service, expires_in=10)
    sent = []

    def handler(request):
        if "login.microsoftonline.com" in request.url.host:  # the switch happens while Microsoft answers
            session = service.store.session
            if between == "the same account again":
                service.store.set(replace(session, access_token="token-b", refresh_token="refresh-b-123456"))
            else:
                if between.startswith("disconnected"):
                    service.store.disconnect()
                if "another" in between:
                    other_account(service, session)
            return httpx.Response(200, json={"access_token": "token-a2", "refresh_token": "refresh-a2-123456", "expires_in": 3600})
        sent.append(request)
        return httpx.Response(200, json={"value": []})

    answering(service, handler)
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    assert sent == []  # nothing went to a mailbox
    for store in (service.store, SessionStore(settings)):  # in memory and on disk
        if between == "disconnected":
            assert store.session is None
        else:
            assert (store.session.access_token, store.session.refresh_token) == ("token-b", "refresh-b-123456")


async def test_a_refused_request_is_not_repeated_in_another_mailbox(service):
    connect(service)
    tokens = []

    def handler(request):
        if "login.microsoftonline.com" in request.url.host:
            return httpx.Response(200, json={"access_token": "token-b2", "expires_in": 3600})
        tokens.append(request.headers.get("authorization"))
        other_account(service, service.store.session)
        return httpx.Response(401, json={})

    answering(service, handler)
    with pytest.raises(LostAccess):
        await service.client.list_folders()
    assert tokens == ["Bearer graph-access-token-xyz"]
    assert service.store.session.access_token == "token-b"


async def test_two_refreshes_of_one_connection_both_succeed(service):
    connect(service, expires_in=10)
    both = asyncio.Event()
    waiting = 0

    async def handler(request):
        nonlocal waiting
        if "login.microsoftonline.com" in request.url.host:
            waiting += 1
            if waiting == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 5)
            return httpx.Response(200, json={"access_token": "graph-access-token-2", "expires_in": 3600})
        return httpx.Response(200, json={"value": []})

    answering(service, handler)
    await asyncio.gather(service.client.list_folders(), service.client.list_folders())  # neither raises
    assert service.store.session.access_token == "graph-access-token-2"
