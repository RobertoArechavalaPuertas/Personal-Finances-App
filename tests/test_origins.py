"""Origins are told apart by how each one names an account. These tests keep that true."""

from datetime import date

from finances.importers import parse_bank_payments, parse_csv
from finances.origins import file_payments, uses_a_bank
from finances.sample import sample_csv
from finances.sync import store
from tests.fake_enable_banking import payment


def test_files_and_the_sample(conn):
    assert file_payments(conn) is None and not uses_a_bank(conn)
    store(conn, parse_csv(sample_csv(date(2026, 1, 31))).transactions)
    store(conn, parse_csv(
        "date,description,amount,currency,account,reference\n2026-01-05,KIOSCO,-1.00,EUR, My account ,\n"
    ).transactions)
    assert file_payments(conn) == (39, ["Cuenta de ejemplo", "My account"]) and not uses_a_bank(conn)


def test_a_bank(conn):
    store(conn, parse_bank_payments([payment("2026-01-05")], "hash-1", "Nómina").transactions)
    assert file_payments(conn) is None and uses_a_bank(conn)
