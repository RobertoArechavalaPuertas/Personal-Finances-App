"""Decide each transaction's category: your corrections, then rules, then Uncategorized.

Categories are worked out when reading, never stored per transaction, so one
correction applies to every past and future payment to that merchant.
"""

import re
import sqlite3
import unicodedata
from typing import NamedTuple

UNCATEGORIZED = "Uncategorized"
TRANSFERS = "Transfers"  # between your own accounts: neither income nor expense
INCOME_CATEGORIES = ("Salary", "Other income")
CATEGORIES = (
    "Food", "Eating out", "Home", "Bills", "Transport", "Health", "Shopping",
    "Leisure", "Subscriptions", "Travel", "Cash", "Fees",
    *INCOME_CATEGORIES, TRANSFERS, UNCATEGORIZED,
)


class Rule(NamedTuple):
    words: str
    category: str
    # A name rule ("MERCADONA") identifies one merchant, so correcting one shop corrects all.
    # A generic rule ("FARMACIA") covers many merchants, which are corrected one by one.
    is_name: bool


def _rules(category: str, names: str = "", generic: str = "") -> list[Rule]:
    return [
        Rule(words.strip(), category, is_name)
        for text, is_name in ((names, True), (generic, False))
        for words in text.split(",")
        if words.strip()
    ]


RULES = [
    *_rules("Food", "MERCADONA, CARREFOUR, LIDL, ALDI, ALCAMPO, EROSKI, CONSUM, HIPERCOR, AHORRAMAS",
            "SUPERMERCADO, SUPERMARKET, PANADERIA, FRUTERIA"),
    *_rules("Eating out", "GLOVO, UBER EATS, JUST EAT, STARBUCKS, MCDONALDS, BURGER KING",
            "RESTAURANTE, CAFETERIA, BAR, PIZZERIA"),
    *_rules("Home", "IKEA, LEROY MERLIN", "ALQUILER, RENT, HIPOTECA"),
    *_rules("Bills", "IBERDROLA, ENDESA, NATURGY, VODAFONE, MOVISTAR, ORANGE",
            "SEGURO, SEGUROS"),
    *_rules("Transport", "RENFE, UBER, CABIFY, REPSOL, CEPSA, EMT", "METRO, TAXI, PARKING, GASOLINERA"),
    *_rules("Health", "SANITAS", "FARMACIA, DENTISTA, CLINICA"),
    *_rules("Shopping", "AMAZON, AMZN, ZARA, DECATHLON, EL CORTE INGLES, FNAC, MEDIAMARKT"),
    *_rules("Leisure", "CINESA, YELMO, STEAM", "CINE, TEATRO, MUSEO, GIMNASIO"),
    *_rules("Subscriptions", "NETFLIX, SPOTIFY, DISNEY PLUS, HBO, AMAZON PRIME, ICLOUD"),
    *_rules("Travel", "RYANAIR, VUELING, IBERIA, BOOKING, AIRBNB", "HOTEL"),
    *_rules("Cash", generic="CAJERO, ATM"),
    *_rules("Fees", generic="COMISION, COMISIONES"),
    *_rules("Salary", generic="NOMINA, SALARY, PAYROLL"),
    *_rules(TRANSFERS, generic="TRASPASO, OWN TRANSFER"),
]
RULES.sort(key=lambda rule: len(rule.words), reverse=True)  # AMAZON PRIME before AMAZON


def categorize(description: str, corrections: dict[str, str]) -> str:
    merchant = merchant_of(description)
    if merchant in corrections:
        return corrections[merchant]
    rule = _matching_rule(_normalize(description))
    return rule.category if rule else UNCATEGORIZED


def merchant_of(description: str) -> str:
    """The name a correction is remembered under. Empty when the bank sent no text."""
    text = _normalize(description)
    rule = _matching_rule(text)
    return rule.words if rule and rule.is_name else text


def load_corrections(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT merchant, category FROM corrections").fetchall())


def remember(conn: sqlite3.Connection, description: str, category: str) -> dict[str, str]:
    """Save a correction for the merchant and return all corrections."""
    merchant = merchant_of(description)
    if category not in CATEGORIES:
        raise ValueError(f"Unknown category: {category}")
    if not merchant:
        raise ValueError("This transaction has no merchant text to remember.")
    with conn:
        conn.execute(
            "INSERT INTO corrections (merchant, category) VALUES (?, ?)"
            " ON CONFLICT (merchant) DO UPDATE SET category = excluded.category",
            (merchant, category),
        )
    return load_corrections(conn)


def _matching_rule(text: str) -> Rule | None:
    return next((rule for rule in RULES if f" {rule.words} " in f" {text} "), None)


def _normalize(description: str) -> str:
    """Upper case, no accents or punctuation, no shop or receipt numbers."""
    plain = unicodedata.normalize("NFKD", description)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).upper()
    words = re.sub(r"[^\w]|_", " ", plain).split()
    kept = [w for w in words if not w.isdigit() and sum(c.isdigit() for c in w) < 3]
    return " ".join(kept or words)
