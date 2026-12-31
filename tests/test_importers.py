import json

import pytest

from finances.importers import ImportFileError, parse, parse_csv, parse_enable_banking

HEADER = "date,description,amount,currency,account,reference\n"


def eb_txn(**changes):
    txn = {
        "entry_reference": "r1",
        "transaction_amount": {"currency": "EUR", "amount": "12.30"},
        "credit_debit_indicator": "DBIT",
        "status": "BOOK",
        "booking_date": "2026-01-05",
        "creditor": {"name": "Mercadona"},
        "debtor": None,
        "remittance_information": ["Card payment"],
    }
    return txn | changes


def eb_file(*txns):
    info = {"identification_hash": "hash-1", "name": "Test Person", "details": "Current account"}
    return json.dumps({"accounts": [{"info": info, "transactions": list(txns)}]})


def test_csv_sign_becomes_direction():
    out, income = parse_csv(
        HEADER + "2026-01-05,MERCADONA,-12.30,EUR,Main,r1\n2026-01-06,PAYROLL,2000,EUR,Main,\n"
    ).transactions
    assert (out.cents, out.direction, out.reference) == (1230, "DBIT", "r1")
    assert (income.cents, income.direction, income.reference) == (200000, "CRDT", None)


def test_csv_accepts_excel_byte_order_mark():
    raw = ("\ufeff" + HEADER + "2026-01-05,CAFÉ,-1.10,EUR,Main,\n").encode("utf-8")
    assert parse("bank.csv", raw).transactions[0].description == "CAFÉ"


@pytest.mark.parametrize(
    "row, problem",
    [
        ("2026-01-05,X,\"-12,30\",EUR,Main,r1", "importe"),
        ("2026-01-05,X,nan,EUR,Main,r1", "importe"),
        ("05/01/2026,X,-12.30,EUR,Main,r1", "fecha"),
        ("2026-01-05,X,-12.30,USD,Main,r1", "EUR"),
        ("2026-01-05,X,-12.30,EUR,,r1", "cuenta"),
        ("2026-01-05,X", "importe"),
    ],
)
def test_bad_csv_row_names_the_line_and_problem(row, problem):
    with pytest.raises(ImportFileError, match=rf"Línea 2.*{problem}"):
        parse_csv(HEADER + row + "\n")


def test_csv_missing_columns():
    with pytest.raises(ImportFileError, match="amount"):
        parse_csv("date,description\n2026-01-05,X\n")


def test_enable_banking_direction_comes_from_indicator():
    paid, received = parse_enable_banking(
        eb_file(
            eb_txn(),
            eb_txn(entry_reference=None, credit_debit_indicator="CRDT", debtor={"name": "ACME"}),
        )
    ).transactions
    assert (paid.cents, paid.direction, paid.description, paid.account) == (
        1230, "DBIT", "Mercadona", "hash-1",
    )
    assert (received.direction, received.description, received.reference) == ("CRDT", "ACME", None)


def test_enable_banking_uses_payment_text_without_a_counterparty():
    result = parse_enable_banking(eb_file(eb_txn(creditor={"name": None})))
    assert result.transactions[0].description == "Card payment"


def test_enable_banking_skips_and_counts_pending():
    result = parse_enable_banking(eb_file(eb_txn(status="PDNG", booking_date=None), eb_txn()))
    assert (len(result.transactions), result.pending) == (1, 1)


@pytest.mark.parametrize(
    "changes, problem",
    [
        ({"transaction_amount": {"currency": "DKK", "amount": "1.00"}}, "EUR"),
        ({"transaction_amount": {"currency": "EUR", "amount": "-1.00"}}, "importe"),
        ({"credit_debit_indicator": "???"}, "credit_debit_indicator"),
        ({"booking_date": "05/01/2026"}, "fecha"),
        ({"transaction_amount": None}, "transaction_amount"),
    ],
)
def test_bad_enable_banking_transaction(changes, problem):
    with pytest.raises(ImportFileError, match=problem):
        parse_enable_banking(eb_file(eb_txn(**changes)))


@pytest.mark.parametrize("raw", [b"{", b"[]", b"{}", b'{"accounts": [1]}', b"\xff\xfe", b""])
def test_unreadable_files_give_a_clear_error(raw):
    with pytest.raises(ImportFileError):
        parse("bank.json", raw)
    with pytest.raises(ImportFileError):
        parse("bank.csv", raw)


@pytest.mark.parametrize("dates, expected", [
    ({"value_date": "2026-01-06", "transaction_date": "2026-01-04"}, "2026-01-06"),
    ({"transaction_date": "2026-01-04"}, "2026-01-04"),
])
def test_another_date_is_used_when_the_booking_date_is_missing(dates, expected):
    result = parse_enable_banking(eb_file(eb_txn(booking_date=None, **dates)))
    assert (result.transactions[0].booking_date, result.undated) == (expected, 0)


def test_a_payment_without_any_date_does_not_stop_the_rest():
    result = parse_enable_banking(eb_file(eb_txn(booking_date=None), eb_txn()))
    assert (len(result.transactions), result.undated, result.pending) == (1, 1, 0)
