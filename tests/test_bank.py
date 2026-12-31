from datetime import UTC, date, datetime, timedelta

import httpx2
import pytest

from finances import bank
from finances.enable_banking import EnableBanking, EnableBankingError, find_key
from finances.importers import parse_csv
from finances.sample import sample_csv
from finances.sync import store
from tests.fake_enable_banking import APP_ID, BANK, CALLBACK, PEM, REAL_BANK, FakeEnableBanking, payment


@pytest.fixture
def api(tmp_path):
    return FakeEnableBanking(tmp_path)


def connect(conn, api):
    bank.start(conn, api.client(), BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])


def connect_real(conn, api):
    api.environment = "PRODUCTION"
    bank.start(conn, api.client(), REAL_BANK)
    bank.finish(conn, api.client(), "good-code", api.started["state"])


def count(conn):
    return conn.execute("SELECT count(*) FROM transactions").fetchone()[0]


def test_asks_only_to_read(conn, api):
    assert bank.start(conn, api.client(), BANK) == "https://auth.enablebanking.com/start"
    assert api.started["aspsp"] == {"name": BANK, "country": "ES"}
    assert api.started["redirect_url"] == CALLBACK
    assert api.started["psu_type"] == "personal"
    access = api.started["access"]
    assert (access["transactions"], access["balances"]) == (True, True)
    assert datetime.fromisoformat(access["valid_until"]) <= datetime.now(UTC) + timedelta(days=180)


def test_access_never_lasts_longer_than_the_bank_allows(conn, api):
    api.max_validity = 3600
    bank.start(conn, api.client(), BANK)
    valid_until = datetime.fromisoformat(api.started["access"]["valid_until"])
    assert valid_until < datetime.now(UTC) + timedelta(hours=1)


def test_only_the_owners_real_bank_is_allowed(conn, api):
    api.environment = "PRODUCTION"
    assert bank.names(api.client()) == [REAL_BANK]
    with pytest.raises(EnableBankingError, match="Bankinter"):
        bank.start(conn, api.client(), "Bankinter")
    assert api.started is None
    assert bank.start(conn, api.client(), REAL_BANK)


def test_a_real_bank_needs_a_private_connection(conn, api):
    api.environment = "PRODUCTION"
    with pytest.raises(EnableBankingError, match="--phone"):
        bank.start(conn, api.client(), REAL_BANK, allow_real=False)
    assert api.started is None


@pytest.mark.parametrize("before", ["file", "sandbox"])
def test_real_payments_never_mix_with_others(conn, api, before):
    if before == "file":
        store(conn, parse_csv(sample_csv(date.today())).transactions)
    else:
        connect(conn, api)
        bank.disconnect(conn, api.client(), BANK)  # even without payments: they may come back
    api.environment = "PRODUCTION"
    with pytest.raises(EnableBankingError, match="base de datos vacía"):
        bank.start(conn, api.client(), REAL_BANK)


def test_mixing_is_checked_again_when_coming_back(conn, api):
    api.environment = "PRODUCTION"
    bank.start(conn, api.client(), REAL_BANK)
    store(conn, parse_csv(sample_csv(date.today())).transactions)
    with pytest.raises(EnableBankingError, match="base de datos vacía"):
        bank.finish(conn, api.client(), "good-code", api.started["state"])
    assert ("POST", "/sessions") not in [r[:2] for r in api.requests]


def test_the_sandbox_is_refused_after_a_real_bank(conn, api):
    connect_real(conn, api)
    bank.start(conn, api.client(), REAL_BANK)  # connecting it again is fine
    api.environment = "SANDBOX"
    with pytest.raises(EnableBankingError, match="base de datos vacía"):
        bank.start(conn, api.client(), BANK)


def test_returns_to_the_address_in_use(conn, api):
    private = "https://mac.tail1.ts.net/bank/callback"
    api.redirect_urls = [CALLBACK, private]
    for host, expected in (("mac.tail1.ts.net", private), ("localhost:8000", CALLBACK), ("other", CALLBACK)):
        bank.start(conn, api.client(), BANK, host=host)
        assert api.started["redirect_url"] == expected


def test_unknown_bank_and_missing_return_address(conn, api):
    with pytest.raises(EnableBankingError, match="Nope"):
        bank.start(conn, api.client(), "Nope")
    api.redirect_urls = ["https://example.com/other"]
    with pytest.raises(EnableBankingError, match="/bank/callback"):
        bank.start(conn, api.client(), BANK)


def test_connected_accounts_have_no_holder_name(conn, api):
    connect(conn, api)
    [connection] = bank.connections(conn)
    assert (connection.bank, connection.accounts) == (BANK, ["Ahorro", "Nómina"])
    assert connection.last_updated is None and not connection.expired
    assert "Secret" not in "\n".join(conn.iterdump())


def test_a_return_only_works_once_and_only_if_started_here(conn, api):
    for state in ("made-up", ""):
        with pytest.raises(EnableBankingError):
            bank.finish(conn, api.client(), "good-code", state)
    connect(conn, api)
    with pytest.raises(EnableBankingError):
        bank.finish(conn, api.client(), "good-code", api.started["state"])


def test_update_reads_every_page_and_adds_no_duplicates(conn, api):
    connect(conn, api)
    today = date.today()
    api.payments["uid-1"] = [payment(str(today - timedelta(days=n))) for n in range(25)]
    api.payments["uid-2"] = [payment(str(today))]
    results = bank.update(conn, api.client())
    assert [(r.account, r.added, r.error) for r in results] == [("Ahorro", 1, None), ("Nómina", 25, None)]
    assert sum(r.added for r in bank.update(conn, api.client())) == 0
    assert count(conn) == 26


def test_first_update_asks_for_all_history_then_only_recent_days(conn, api):
    connect(conn, api)
    bank.update(conn, api.client())
    bank.update(conn, api.client())
    asked = [params for _, path, params in api.requests if path == "/accounts/uid-1/transactions"]
    assert asked == [
        {"strategy": "longest"},
        {"date_from": str(date.today() - timedelta(days=14))},
    ]


def test_pending_payments_wait(conn, api):
    connect(conn, api)
    api.payments["uid-1"] = [payment(None, status="PDNG"), payment(str(date.today()))]
    assert [(r.added, r.pending) for r in bank.update(conn, api.client())] == [(0, 0), (1, 1)]


def test_one_failing_account_does_not_stop_the_other(conn, api):
    connect(conn, api)
    api.payments["uid-1"] = [payment(str(date.today()))]
    api.errors["/accounts/uid-2/transactions"] = (429, "ASPSP_RATE_LIMIT_EXCEEDED")
    failed, worked = bank.update(conn, api.client())
    assert "límite" in failed.error and worked.added == 1
    del api.errors["/accounts/uid-2/transactions"]
    bank.update(conn, api.client())
    asked = [params for _, path, params in api.requests if path == "/accounts/uid-2/transactions"]
    assert asked[-1] == {"strategy": "longest"}  # it still needs its history


def test_nothing_is_stored_when_a_later_page_is_bad(conn, api):
    connect(conn, api)
    api.payments["uid-1"] = [payment(str(date.today()), f"{n}.00") for n in range(1, 11)]
    api.payments["uid-1"].append(payment(str(date.today()), "oops"))
    assert "importe" in bank.update(conn, api.client())[1].error
    assert count(conn) == 0


def test_ended_access_asks_to_connect_again(conn, api):
    connect(conn, api)
    api.errors["/accounts/uid-1/transactions"] = (401, "EXPIRED_SESSION")
    assert "vuelve a conectarlo" in bank.update(conn, api.client())[1].error.lower()


def test_connecting_again_replaces_the_connection_and_keeps_payments(conn, api):
    connect(conn, api)
    api.payments["uid-1"] = [payment(str(date.today()))]
    bank.update(conn, api.client())
    connect(conn, api)
    assert len(bank.connections(conn)) == 1
    assert sum(r.added for r in bank.update(conn, api.client())) == 0
    assert count(conn) == 1


def test_disconnect_ends_access_and_keeps_payments(conn, api):
    connect(conn, api)
    api.payments["uid-1"] = [payment(str(date.today()))]
    bank.update(conn, api.client())
    bank.disconnect(conn, api.client(), BANK)
    assert api.requests[-1][:2] == ("DELETE", "/sessions/session-1")
    assert bank.connections(conn) == [] and count(conn) == 1


@pytest.mark.parametrize("error, gone", [((404, "SESSION_DOES_NOT_EXIST"), True), ((500, None), False)])
def test_disconnect_only_forgets_when_access_has_ended(conn, api, error, gone):
    connect(conn, api)
    api.errors["/sessions/session-1"] = error
    if gone:
        bank.disconnect(conn, api.client(), BANK)
    else:
        with pytest.raises(EnableBankingError):
            bank.disconnect(conn, api.client(), BANK)
    assert (bank.connections(conn) == []) == gone


@pytest.mark.parametrize(
    "reply",
    [httpx2.Response(502, text="<html>"), httpx2.Response(200, text="hi"), httpx2.Response(200, json={}),
     httpx2.Response(200, json=[]), httpx2.ConnectError("secret detail")],
)
def test_strange_answers_give_a_clear_error(api, reply):
    def answer(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = EnableBanking(api.key_file, httpx2.MockTransport(answer))
    with pytest.raises(EnableBankingError) as error:
        client.banks()
    assert "secret detail" not in str(error.value)


def test_pages_that_never_end_are_stopped(api):
    page = {"transactions": [], "continuation_key": "same"}
    client = EnableBanking(api.key_file, httpx2.MockTransport(lambda r: httpx2.Response(200, json=page)))
    with pytest.raises(EnableBankingError):
        client.transactions("uid-1", None)


def test_finding_the_key(tmp_path, monkeypatch):
    monkeypatch.delenv("FINANCES_KEY", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    with pytest.raises(EnableBankingError, match="No hay ninguna clave"):
        find_key()
    folder = tmp_path / ".finances"
    folder.mkdir()
    key = folder / f"{APP_ID}.pem"
    key.write_bytes(PEM)
    assert find_key() == key
    (folder / "other.pem").write_bytes(PEM)
    with pytest.raises(EnableBankingError, match="más de una"):
        find_key()
    monkeypatch.setenv("FINANCES_KEY", str(key))
    assert find_key() == key


def test_unusable_key_files(tmp_path):
    renamed = tmp_path / f"{APP_ID} (1).pem"
    renamed.write_bytes(PEM)
    broken = tmp_path / f"{APP_ID}.pem"
    broken.write_text("not a key")
    for path in (renamed, broken, tmp_path / "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee.pem"):
        with pytest.raises(EnableBankingError):
            EnableBanking(path)


def test_an_account_left_for_months_can_be_updated(conn, api):
    """Many banks only give the last 90 days and refuse an earlier start."""
    connect(conn, api)
    long_ago = date.today() - timedelta(days=100)
    conn.execute("UPDATE bank_accounts SET last_updated = ?", (str(long_ago),))
    conn.commit()
    api.oldest_day = date.today() - timedelta(days=90)
    api.payments["uid-1"] = [payment(str(date.today())), payment(str(long_ago))]
    result = bank.update(conn, api.client())[1]
    assert (result.added, result.error, result.gap_since) == (1, None, str(long_ago))
    result = bank.update(conn, api.client())[1]
    assert (result.added, result.gap_since) == (0, None)


def test_a_payment_without_a_date_does_not_block_its_account(conn, api):
    connect(conn, api)
    today = str(date.today())
    api.payments["uid-1"] = [payment(today), payment(None, "2.00"), payment(None, "3.00", value_date=today)]
    result = bank.update(conn, api.client())[1]
    assert (result.added, result.undated, result.error) == (2, 1, None)


def test_connecting_again_closes_the_earlier_access(conn, api):
    connect(conn, api)
    connect(conn, api)
    assert api.requests[-1][:2] == ("DELETE", "/sessions/session-1")
    bank.disconnect(conn, api.client(), BANK)
    assert api.requests[-1][:2] == ("DELETE", "/sessions/session-2")


@pytest.mark.parametrize("error, warns", [((404, "SESSION_DOES_NOT_EXIST"), False), ((500, None), True)])
def test_says_when_the_earlier_access_could_not_be_closed(conn, api, error, warns):
    connect(conn, api)
    api.errors["/sessions/session-1"] = error
    bank.start(conn, api.client(), BANK)
    warning = bank.finish(conn, api.client(), "good-code", api.started["state"])
    assert bool(warning) == warns
    assert len(bank.connections(conn)) == 1  # connected either way
