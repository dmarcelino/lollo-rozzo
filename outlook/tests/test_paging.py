"""The cursors of mail lists and searches (openspec: outlook/mail-paging): the store by
itself, and when the service empties it."""

from dataclasses import replace

import pytest

from lollo_outlook.paging import KEEP_SECONDS, MAX_CURSORS, Page, PageStore

from .conftest import RENEWED, session

LINK = "https://outlook.office.com/api/v2.0/users/team%40example.com/messages?$search=%22invoice%22&$skip=20"
PAGE = Page(LINK, "search_messages", 1, False, {"query": "invoice", "mailbox": "team@example.com"})
HOLDS = ("search_messages", 1, False)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    return PageStore(clock)


def test_a_cursor_is_found_again_and_again(store):
    cursor = store.keep(PAGE, store.clears)
    assert store.find(cursor, *HOLDS) is PAGE and store.find(cursor, *HOLDS) is PAGE


def test_an_unknown_cursor_is_not_found(store):
    store.keep(PAGE, store.clears)
    assert store.find("AAAAAAAAAAAAAAAAAAAAAA", *HOLDS) is None and store.find("", *HOLDS) is None


def test_a_cursor_lasts_an_hour_and_is_then_dropped(store, clock):
    cursor = store.keep(PAGE, store.clears)
    clock.now += KEEP_SECONDS - 1
    assert store.find(cursor, *HOLDS) is PAGE
    clock.now += 1
    assert store.find(cursor, *HOLDS) is None and len(store) == 0


def test_past_200_the_oldest_goes_first(store):
    cursors = [store.keep(PAGE, store.clears) for _ in range(MAX_CURSORS + 1)]
    assert MAX_CURSORS == 200 and len(store) == 200 and len(set(cursors)) == 201
    assert store.find(cursors[0], *HOLDS) is None
    assert all(store.find(c, *HOLDS) for c in cursors[1:])


@pytest.mark.parametrize(
    "asked", [("list_messages", 1, False), ("search_messages", 2, False), ("search_messages", 1, True)]
)
def test_another_tool_connection_or_headers_choice_finds_nothing(store, asked):
    cursor = store.keep(PAGE, store.clears)
    assert store.find(cursor, *asked) is None
    assert store.find(cursor, *HOLDS) is PAGE


def test_a_cursor_and_a_page_shown_in_a_log_say_nothing_of_the_call(store):
    cursor = store.keep(PAGE, store.clears)
    assert len(cursor) == 22
    for word in ("invoice", "team", "example", "skip", "https", "outlook"):
        assert word not in cursor and word not in repr(replace(PAGE, followed=frozenset({LINK}))), word


def test_a_page_got_across_a_clear_is_not_kept(store):
    before = store.clears
    store.clear()
    assert store.find(store.keep(PAGE, before), *HOLDS) is None and len(store) == 0


# ── the service ──────────────────────────────────────────────────────────────


def kept(service):
    service.pages.keep(PAGE, service.pages.clears)
    assert len(service.pages) == 1


async def test_signing_in_and_disconnecting_empty_the_store(service):
    kept(service)
    service.connect(session())
    assert len(service.pages) == 0
    kept(service)
    await service.disconnect()
    assert len(service.pages) == 0


async def test_a_token_renewal_keeps_the_cursors(service, fake_outlook):
    service.connect(session(expires_in=10))
    kept(service)
    await service.client.list_folders()
    assert fake_outlook.renewals == 1 and service.store.session.token == RENEWED
    assert len(service.pages) == 1


def test_only_a_changed_screening_switch_empties_the_store(service):
    kept(service)
    service.set_screening(False)  # as it was
    assert len(service.pages) == 1
    service.set_screening(True)
    assert len(service.pages) == 0
