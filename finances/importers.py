"""Turn a CSV or an Enable Banking JSON file into transactions.

A file is accepted whole or rejected with a message that says what to fix.
Amounts are whole cents and never negative; `direction` says which way money went.
"""

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date

CSV_COLUMNS = ("date", "description", "amount", "currency", "account", "reference")


class ImportFileError(Exception):
    """The file can't be loaded; the message is shown to the user."""


@dataclass(frozen=True)
class Transaction:
    account: str
    account_name: str
    booking_date: str  # YYYY-MM-DD
    cents: int
    direction: str  # DBIT = money out, CRDT = money in
    description: str
    reference: str | None = None
    payment_text: str = ""  # what the bank says about it, apart from who it was with
    merchant_code: str = ""  # the kind of merchant (ISO 18245), if the bank says it


@dataclass(frozen=True)
class ParsedFile:
    transactions: list[Transaction]
    pending: int = 0
    undated: int = 0  # booked, but the bank gave no date at all


def parse(filename: str, raw: bytes) -> ParsedFile:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFileError("El archivo no es texto UTF-8.") from None
    if filename.lower().endswith(".json"):
        return parse_enable_banking(text)
    return parse_csv(text)


def parse_csv(text: str) -> ParsedFile:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = [c for c in CSV_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ImportFileError(f"Al CSV le faltan estas columnas: {', '.join(missing)}.")
    transactions = []
    try:
        for row in reader:
            try:
                transactions.append(_from_csv(row))
            except ImportFileError as error:
                raise ImportFileError(f"Línea {reader.line_num}: {error}") from None
    except csv.Error as error:
        raise ImportFileError(f"Línea {reader.line_num}: {error}") from None
    return ParsedFile(transactions)


def _from_csv(row: dict) -> Transaction:
    amount = (row["amount"] or "").strip()
    account = (row["account"] or "").strip()
    cents = _cents(amount.removeprefix("-"))
    _require_eur(row["currency"])
    if not account:
        raise ImportFileError("la cuenta está vacía.")
    return Transaction(
        account=account,
        account_name=account,
        booking_date=_date(row["date"]),
        cents=cents,
        direction="DBIT" if amount.startswith("-") else "CRDT",
        description=_clean(row["description"]),
        reference=(row["reference"] or "").strip() or None,
    )


def parse_enable_banking(text: str) -> ParsedFile:
    """Read the export format of Enable Banking's sample data: accounts with transactions."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ImportFileError("El archivo no es un JSON válido.") from None
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        raise ImportFileError("El JSON no tiene la lista 'accounts'.")
    transactions, pending, undated = [], 0, 0
    try:
        for account in data["accounts"]:
            info = account["info"]
            # The hash identifies the account across sessions without storing its IBAN.
            account_id = info["identification_hash"]
            if not isinstance(account_id, str) or not account_id:
                raise ImportFileError("Una cuenta no tiene identification_hash.")
            parsed = parse_bank_payments(account["transactions"], account_id, account_name(info))
            transactions += parsed.transactions
            pending += parsed.pending
            undated += parsed.undated
    except KeyError as error:
        raise ImportFileError(f"Al JSON le falta {error}.") from None
    except (TypeError, AttributeError):
        raise ImportFileError("El JSON no tiene el formato de Enable Banking.") from None
    return ParsedFile(transactions, pending, undated)


def account_name(info: dict) -> str:
    """A name for an Enable Banking account. Its `name` is the holder's, so it is not used."""
    return _clean(info.get("details")) or _clean(info.get("product")) or "Cuenta bancaria"


def parse_bank_payments(items: list[dict], account: str, name: str) -> ParsedFile:
    """Read Enable Banking transactions of one account."""
    transactions, pending, undated = [], 0, 0
    for number, item in enumerate(items, start=1):
        try:
            # Pending payments can still change, so wait until the bank books them.
            if item["status"] != "BOOK":
                pending += 1
                continue
            day = item.get("booking_date") or item.get("value_date") or item.get("transaction_date")
            if not day:
                undated += 1
                continue
            transactions.append(_from_enable_banking(item, _date(day), account, name))
        except ImportFileError as error:
            raise ImportFileError(f"Movimiento {number}: {error}") from None
        except KeyError as error:
            raise ImportFileError(f"Al movimiento {number} le falta {error}.") from None
        except (TypeError, AttributeError):
            raise ImportFileError(
                f"El movimiento {number} no tiene el formato de Enable Banking (revisa transaction_amount)."
            ) from None
    return ParsedFile(transactions, pending, undated)


def _from_enable_banking(item: dict, day: str, account: str, account_name: str) -> Transaction:
    direction = item["credit_debit_indicator"]
    if direction not in ("DBIT", "CRDT"):
        raise ImportFileError("credit_debit_indicator debe ser DBIT o CRDT.")
    _require_eur(item["transaction_amount"]["currency"])
    other_party = item.get("creditor" if direction == "DBIT" else "debtor") or {}
    payment_text = _clean(" ".join(item.get("remittance_information") or []))
    return Transaction(
        account=account,
        account_name=account_name,
        booking_date=day,
        cents=_cents(item["transaction_amount"]["amount"]),
        direction=direction,
        description=_clean(other_party.get("name")) or payment_text,
        reference=item.get("entry_reference") or None,
        payment_text=payment_text,
        merchant_code=_clean(item.get("merchant_category_code")),
    )


def _cents(value: str) -> int:
    match = re.fullmatch(r"([0-9]{1,12})(?:\.([0-9]{1,2})0*)?", str(value))
    if not match:
        raise ImportFileError(f"el importe {value!r} debe escribirse como 1234.56.")
    return int(match[1]) * 100 + int((match[2] or "0").ljust(2, "0"))


def _date(value: str | None) -> str:
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError:
        raise ImportFileError(f"la fecha {value!r} debe escribirse como 2026-01-31.") from None


def _require_eur(currency: str | None) -> None:
    if (currency or "").strip() != "EUR":
        raise ImportFileError(f"por ahora solo se admiten euros (EUR), no {currency!r}.")


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())
