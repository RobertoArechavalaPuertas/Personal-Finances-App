"""Asking the bank without the user, and what needs the user's attention."""

from datetime import UTC, date, datetime, timedelta

import pytest

from finances import bank, db
from finances.enable_banking import EnableBankingError
from finances.updater import Updater
from tests.fake_enable_banking import BANK, FakeEnableBanking, payment

TODAY = str(date.today())


@pytest.fixture
def api(tmp_path):
    return FakeEnableBanking(tmp_path)


@pytest.fixture
def path(tmp_path, api):
    path = tmp_path / "test.db"
    conn = db.connect(path)
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])
    conn.close()
    return path


def reads(api):
    return sum(path.endswith("/transactions") for _, path, _ in api.requests)


def later(path, **time):
    """As if this much time had passed since the last question."""
    conn = db.connect(path)
    conn.execute("UPDATE bank_accounts SET checked_at = ?", ((datetime.now(UTC) - timedelta(**time)).isoformat(),))
    conn.commit()
    conn.close()


def problems(path):
    conn = db.connect(path)
    found = [c.problem for c in bank.connections(conn)]
    conn.close()
    return found


def test_asks_at_once_and_then_every_six_hours(path, api):
    updater = Updater(path, api.client)
    updater.check()
    assert reads(api) == 2  # two accounts
    updater.check()
    Updater(path, api.client).check()  # also after starting the app again
    later(path, hours=5, minutes=50)
    updater.check()
    assert reads(api) == 2
    later(path, hours=6, minutes=1)
    updater.check()
    assert reads(api) == 4


def test_the_button_also_counts(path, api):
    conn = db.connect(path)
    bank.update(conn, api.client())
    Updater(path, api.client).check()
    assert reads(api) == 2


def test_a_failure_is_shown_and_not_repeated_at_once(path, api):
    api.errors["/accounts/uid-1/transactions"] = (500, "ASPSP_ERROR")
    updater = Updater(path, api.client)
    updater.check()
    updater.check()
    assert reads(api) == 2
    assert "problem" in problems(path)[0]
    api.errors.clear()
    later(path, hours=7)
    updater.check()
    assert problems(path) == [None]


def test_a_missing_key_does_not_stop_it(path):
    calls = []

    def no_key():
        calls.append(1)
        raise EnableBankingError("No key found.")

    updater = Updater(path, no_key)
    updater.check()
    updater.check()
    assert len(calls) == 1 and "No key found." in problems(path)[0]


def test_nothing_connected_asks_nothing(tmp_path):
    def never():
        raise AssertionError

    Updater(tmp_path / "empty.db", never).check()


def test_an_unexpected_error_does_not_end_the_thread(path, api, monkeypatch):
    updater = Updater(path, api.client, every_seconds=0.01)
    calls = []

    def broken():
        calls.append(1)
        if len(calls) >= 3:
            updater.stopped.set()
        raise RuntimeError

    monkeypatch.setattr(updater, "check", broken)
    updater.start()
    updater.thread.join(5)
    assert len(calls) == 3


@pytest.mark.parametrize("days, text", [(-1, "ha caducado"), (3, "caduca el"), (30, None)])
def test_access_that_ends_is_announced(path, days, text):
    conn = db.connect(path)
    conn.execute("UPDATE bank_connections SET valid_until = ?", ((datetime.now(UTC) + timedelta(days=days)).isoformat(),))
    conn.commit()
    [problem] = problems(path)
    assert (text in problem) if text else problem is None
