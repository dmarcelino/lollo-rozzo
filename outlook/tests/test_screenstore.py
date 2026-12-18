"""What screening keeps, for how long and for whom (openspec screen-outlook-mail, D7)."""

import pytest

from lollo_outlook import screenstore
from lollo_outlook.screenstore import DAY, KEEP_SECONDS, ScreenStore, TrustedError, Withheld

from .conftest import verdict

SUSPECT = verdict("suspect", "hidden_text@own")


def item(key: str, date: str = "2026-01-20T09:00:00Z", **over) -> Withheld:
    fields = {"kind": "message", "mailbox": "", "sender": "hal@example.com", "subject": "Lunch", "verdict": SUSPECT}
    return Withheld(key=key, date=date, **{**fields, **over})


@pytest.fixture
def clock():
    return [1_000_000.0]


@pytest.fixture
def store(tmp_path, clock):
    s = ScreenStore(str(tmp_path / "screening.db"), now=lambda: clock[0])
    s.use_account("alfred@gmail.com")
    yield s
    s.close()


def test_it_starts_off_and_survives_a_restart(store, tmp_path, clock):
    assert not store.enabled and store.trusted() == []
    store.set_enabled(True)
    store.set_trusted("hal@example.com")
    store.save_verdict("v", verdict())
    store.withhold(item("w"))
    store.withhold(item("r"))
    store.release("r")
    store.count_unscreened("u")
    again = ScreenStore(str(tmp_path / "screening.db"), now=lambda: clock[0])
    assert again.enabled and again.trusted() == ["hal@example.com"]
    assert again.verdict("v") == verdict()
    assert again.withheld() == [item("w")] and again.released("r") and again.unscreened_last_day() == 1


def test_the_trusted_list_takes_full_addresses_only(store):
    assert store.set_trusted("Hal@Example.com, lucius@example.com\nhal@example.com") == ["hal@example.com", "lucius@example.com"]
    for bad in ("@example.com", "example.com", "hal@example.com *@example.com", "hal"):
        with pytest.raises(TrustedError, match="full address"):
            store.set_trusted(bad)
    with pytest.raises(TrustedError, match="at most"):
        store.set_trusted(" ".join(f"a{i}@example.com" for i in range(screenstore.MAX_TRUSTED + 1)))
    assert store.trusted() == ["hal@example.com", "lucius@example.com"]


def test_an_incomplete_verdict_is_never_stored(store):
    with pytest.raises(ValueError):
        store.save_verdict("v", verdict("suspect", "hidden_text@own", complete=False))


def test_verdicts_and_withheld_items_end_after_30_days(store, clock):
    store.save_verdict("v", verdict())
    store.withhold(item("a"))
    store.withhold(item("b"))
    store.release("a")
    clock[0] += KEEP_SECONDS - 1
    store.withhold(item("b"))  # an agent met it again
    clock[0] += 2
    assert store.verdict("v") is None
    assert [w.key for w in store.withheld()] == ["b"]
    clock[0] += KEEP_SECONDS
    assert store.withheld() == []
    assert store.released("a"), "a release has no end"


def test_each_table_has_a_limit_the_oldest_go(store, clock, monkeypatch):
    for name in ("MAX_VERDICTS", "MAX_WITHHELD", "MAX_RELEASES", "MAX_UNSCREENED"):
        monkeypatch.setattr(screenstore, name, 3)
    for i in range(5):
        clock[0] += 1
        store.save_verdict(f"k{i}", verdict())
        store.withhold(item(f"r{i}"))
        store.release(f"r{i}")
        store.withhold(item(f"k{i}"))
        store.count_unscreened(f"k{i}")
    assert [store.verdict(f"k{i}") is not None for i in range(5)] == [False, False, True, True, True]
    assert {w.key for w in store.withheld()} == {"k2", "k3", "k4"}
    assert [store.released(f"r{i}") for i in range(5)] == [False, False, True, True, True]
    assert store.unscreened_last_day() == 3


def test_the_newest_mail_comes_first_and_is_kept_as_one_line(store):
    store.withhold(item("old", "2026-01-01T09:00:00Z"))
    store.withhold(item("new", "2026-02-01T09:00:00Z", subject="a\nb‮c"))
    got = store.withheld()
    assert [w.key for w in got] == ["new", "old"]
    assert "\n" not in got[0].subject and "‮" not in got[0].subject


def test_only_a_listed_item_is_released(store):
    assert not store.release("nothing") and not store.released("nothing")


def test_unscreened_deliveries_are_counted_once_each_for_a_day(store, clock):
    store.count_unscreened("a")
    store.count_unscreened("a")
    store.count_unscreened("b")
    assert store.unscreened_last_day() == 2
    clock[0] += DAY + 1
    assert store.unscreened_last_day() == 0


def test_another_account_finds_nothing_of_the_earlier_one(store, tmp_path):
    store.set_enabled(True)
    store.set_trusted("hal@example.com")
    store.save_verdict("v", verdict())
    store.withhold(item("w", subject="KNOWN_SUBJECT"))
    store.withhold(item("r"))
    store.release("r")
    store.count_unscreened("u")
    assert not store.use_account("alfred@gmail.com") and store.withheld()
    assert store.use_account("hal@example.com")
    assert store.withheld() == [] and store.verdict("v") is None and not store.released("r")
    assert store.unscreened_last_day() == 0
    assert store.enabled and store.trusted() == ["hal@example.com"]
    assert b"KNOWN_SUBJECT" not in (tmp_path / "screening.db").read_bytes()
