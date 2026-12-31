"""Categories the user can edit, and which one each payment belongs to.

A payment's category is, in this order: the one chosen for that payment alone, the one
chosen for its merchant, a built-in rule, Uncategorized. Only the user's choices are
stored; the rest is worked out when reading, so a change applies to every payment.

A Bizum is never sorted by the app: only the choice for that payment alone counts.
"""

import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import NamedTuple

from finances import backup

# How a category's money counts. "ignored" is for moves between accounts that are both here;
# "savings" is for money set aside in one that isn't: it lowers the balance, but was not spent.
KINDS = {"expense": "Gasto", "income": "Ingreso", "savings": "Ahorro", "ignored": "No cuenta"}
NOT_SPENT = ("savings", "ignored")
UNCATEGORIZED = "uncategorized"  # the kind of the one built-in category
MAX_NAME_LENGTH = 40


class CategoryError(ValueError):
    """The change is not possible; the message is shown to the user."""


class Category(NamedTuple):
    id: int
    name: str
    kind: str


class Rule(NamedTuple):
    words: str
    group: str  # looked up in the rule_targets table. Never shown: it is not the category's name
    # A name rule ("MERCADONA") identifies one merchant, so choosing for one shop covers all.
    # A generic rule ("FARMACIA") covers many merchants, which are chosen one by one.
    is_name: bool


def _rules(group: str, names: str = "", generic: str = "") -> list[Rule]:
    return [
        Rule(words.strip(), group, is_name)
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
    *_rules("Transfers", generic="TRASPASO, OWN TRANSFER"),
]
# The kind of merchant, as an ISO 18245 code, for the banks that send it with the payment.
MERCHANT_CODES = {
    code: group
    for group, codes in {
        "Food": "5411 5422 5441 5451 5462 5499",
        "Eating out": "5811 5812 5813 5814",
        "Home": "5200 5211 5231 5251 5261 5712 5713 5714 5718 5719 5722",
        "Bills": "4814 4899 4900 6300",
        "Transport": "4011 4111 4112 4121 4131 4784 5541 5542 5552 7523",
        "Health": "5912 5975 5976 8011 8021 8031 8041 8042 8043 8049 8050 8062 8071 8099",
        "Shopping": "5311 5611 5621 5631 5641 5651 5655 5661 5691 5699 5732 5734 5941 5942 5945 5977",
        "Leisure": "7832 7841 7922 7929 7932 7933 7941 7991 7996 7997 7998 7999",
        "Travel": "4411 4511 4722 7011 7012 7512",
        "Cash": "6010 6011",
    }.items()
    for code in codes.split()
}

RULES.sort(key=lambda rule: len(rule.words), reverse=True)  # AMAZON PRIME before AMAZON


# Words that say how money moved, not who it was with.
PAYMENT_WORDS = set(
    "BIZUM TRANSFERENCIA TRANSFERENCIAS TRANSF TRANSFER PAGO COMPRA RECIBO ADEUDO ABONO INGRESO CARGO ENVIO"
    " RECIBIDA RECIBIDO EMITIDA EMITIDO ENVIADA ENVIADO REALIZADA REALIZADO ORDENADA ORDENADO INMEDIATA"
    " TARJETA TARJ CON DE DEL A AL EN POR FAVOR SU LA EL PARA IBAN".split()
)


class Categorizer:
    """Everything needed to categorize payments, read once from the database."""

    def __init__(self, conn: sqlite3.Connection):
        self._categories = {c.id: c for c in all_categories(conn)}
        self._merchants = dict(map(tuple, conn.execute(
            "SELECT merchant, category_id FROM merchant_categories"
        )))
        self._confirmed = {row[0] for row in conn.execute(
            "SELECT merchant FROM merchant_categories WHERE choice_moved = 0"
        )}
        self._rules = dict(map(tuple, conn.execute("SELECT * FROM rule_targets")))
        self._uncategorized = next(
            c for c in self._categories.values() if c.kind == UNCATEGORIZED
        )

    def is_chosen(
        self, description: str, chosen_id: int | None, moved: bool = False, payment_text: str = ""
    ) -> bool:
        """Whether the user picked the category as it is now, for the payment or its merchant."""
        if chosen_id is not None:
            return not moved
        return not is_bizum(description, payment_text) and merchant_of(description) in self._confirmed

    def category_of(
        self, description: str, chosen_id: int | None, payment_text: str = "", merchant_code: str = ""
    ) -> Category:
        if is_bizum(description, payment_text):
            return self._categories[chosen_id] if chosen_id else self._uncategorized
        category_id = (
            chosen_id
            or self._merchants.get(merchant_of(description))
            or self._rule_target(description)
            or self._rules.get(MERCHANT_CODES.get(merchant_code))
        )
        if not category_id and not self.may_be_transfer(description, payment_text):
            category_id = self._rule_target(payment_text)
        return self._categories[category_id] if category_id else self._uncategorized

    def may_be_transfer(self, description: str, payment_text: str) -> bool:
        """Whether only what the payment says, not who it was with, would take it out of the expenses.

        Anyone can write "TRASPASO" when paying a third party, so that alone must not hide it.
        Without a name, the description is the text itself, and its rule applies as usual.
        """
        target = None if self._rule_target(description) else self._rule_target(payment_text)
        return target is not None and self._categories[target].kind in NOT_SPENT

    def _rule_target(self, text: str) -> int | None:
        rule = _matching_rule(normalize(text))
        return self._rules[rule.group] if rule else None


def is_bizum(description: str, payment_text: str = "") -> bool:
    """Money between people through Bizum, sent or received: "Envío Bizum pádel"."""
    return any(re.fullmatch(r"BIZUM\d*", word) for word in _words(f"{description} {payment_text}"))


def merchant_of(description: str) -> str:
    """The name a choice is remembered under. Empty when the bank sent no text."""
    text = normalize(description)
    rule = _matching_rule(text)
    if rule and rule.is_name:
        return rule.words
    if set(text.split()) <= PAYMENT_WORDS:  # only the number tells who it was: "BIZUM 600111222"
        return " ".join(_words(description))
    return text


def all_categories(conn: sqlite3.Connection) -> list[Category]:
    """In alphabetical order, with Uncategorized last."""
    rows = [Category(*row) for row in conn.execute("SELECT id, name, kind FROM categories")]
    return sorted(rows, key=lambda c: (c.kind == UNCATEGORIZED, _comparable(c.name)))


def create(conn: sqlite3.Connection, name: str, kind: str) -> None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        name = _checked(conn, name, kind)
        conn.execute("INSERT INTO categories (name, kind) VALUES (?, ?)", (name, kind))


def update(conn: sqlite3.Connection, category_id: int, name: str, kind: str) -> None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        before = _editable(conn, category_id)
        name = _checked(conn, name, kind, ignore_id=category_id)
        conn.execute("UPDATE categories SET name = ?, kind = ? WHERE id = ?", (name, kind, category_id))
        if kind != before.kind:
            for table in ("transactions", "merchant_categories"):
                conn.execute(f"UPDATE {table} SET choice_moved = 1 WHERE category_id = ?", (category_id,))


def delete(conn: sqlite3.Connection, category_id: int, move_to: int) -> None:
    """Delete a category after moving its payments, merchants and rules to another."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        _editable(conn, category_id)
        _get(conn, move_to)
        if move_to == category_id:
            raise CategoryError("Elige otra categoría a la que pasar los movimientos.")
        for table in ("transactions", "merchant_categories"):
            conn.execute(
                f"UPDATE {table} SET category_id = ?, choice_moved = 1 WHERE category_id = ?",
                (move_to, category_id),
            )
        conn.execute(
            "UPDATE rule_targets SET category_id = ? WHERE category_id = ?", (move_to, category_id)
        )
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))


class Choices(NamedTuple):
    """How much the user has chosen, which starting again removes."""

    payments: int
    merchants: int
    links: int


def choices(conn: sqlite3.Connection) -> Choices:
    return Choices(*conn.execute(
        "SELECT (SELECT count(*) FROM transactions WHERE category_id IS NOT NULL),"
        " (SELECT count(*) FROM merchant_categories),"
        " (SELECT count(*) FROM transactions WHERE pays_back IS NOT NULL)"
    ).fetchone())


def start_again(conn: sqlite3.Connection, path: str | Path) -> None:
    """Forget every choice and link, after copying the database. Payments and categories stay."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # nothing can change between the copy and the removal
        try:
            backup.before(Path(path), "start-again")
        except (OSError, sqlite3.Error) as error:
            raise CategoryError(
                f"No se ha cambiado nada, porque antes no se ha podido hacer una copia. El problema: {error}"
            ) from error
        conn.execute("UPDATE transactions SET category_id = NULL, choice_moved = 0, pays_back = NULL")
        conn.execute("DELETE FROM merchant_categories")


def assign(
    conn: sqlite3.Connection, transaction_id: int, category_id: int, whole_merchant: bool
) -> None:
    """Choose the category of one payment, or of every payment to its merchant.

    Payments moved one by one keep their own choice when their merchant changes. A payment that
    pays back an expense keeps following it, unless the choice is for that payment alone.
    """
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        _get(conn, category_id)
        row = conn.execute(
            "SELECT description, payment_text FROM transactions WHERE id = ?", (transaction_id,)
        ).fetchone()
        if row is None:
            raise CategoryError("Ese movimiento no existe.")
        if whole_merchant:
            if is_bizum(row["description"], row["payment_text"]):
                raise CategoryError("Cada bizum se elige por separado: no tiene un comercio que recordar.")
            merchant = merchant_of(row["description"])
            if not merchant:
                raise CategoryError("El banco no ha enviado ningún texto, así que no hay un comercio que recordar.")
            conn.execute(
                "INSERT INTO merchant_categories (merchant, category_id) VALUES (?, ?)"
                " ON CONFLICT (merchant) DO UPDATE SET category_id = excluded.category_id, choice_moved = 0",
                (merchant, category_id),
            )
            waiting = conn.execute("SELECT id, description FROM transactions WHERE is_new = 1").fetchall()
            conn.executemany(
                "UPDATE transactions SET is_new = 0 WHERE id = ?",
                [(new["id"],) for new in waiting if merchant_of(new["description"]) == merchant],
            )
        conn.execute(
            "UPDATE transactions SET category_id = ?, choice_moved = 0, is_new = 0,"
            " pays_back = CASE WHEN ? THEN pays_back END WHERE id = ?",
            (None if whole_merchant else category_id, whole_merchant, transaction_id),
        )


def _get(conn: sqlite3.Connection, category_id: int) -> Category:
    row = conn.execute(
        "SELECT id, name, kind FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise CategoryError("Esa categoría no existe.")
    return Category(*row)


def _editable(conn: sqlite3.Connection, category_id: int) -> Category:
    category = _get(conn, category_id)
    if category.kind == UNCATEGORIZED:
        raise CategoryError(f"«{category.name}» viene con la app y no se puede cambiar.")
    return category


def _checked(
    conn: sqlite3.Connection, name: str, kind: str, ignore_id: int | None = None
) -> str:
    """Return the tidied name, or raise if the name or kind is not valid."""
    name = " ".join(name.split())
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise CategoryError(f"El nombre debe tener entre 1 y {MAX_NAME_LENGTH} caracteres.")
    if kind not in KINDS:
        raise CategoryError("Elige cómo cuenta la categoría.")
    for other in all_categories(conn):
        if other.id != ignore_id and _comparable(other.name) == _comparable(name):
            raise CategoryError(f"Ya hay una categoría que se llama «{other.name}».")
    return name


def _comparable(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _matching_rule(text: str) -> Rule | None:
    return next((rule for rule in RULES if f" {rule.words} " in f" {text} "), None)


def normalize(description: str) -> str:
    """Upper case, no accents or punctuation, no shop or receipt numbers."""
    words = _words(description)
    kept = [w for w in words if not w.isdigit() and sum(c.isdigit() for c in w) < 3]
    return " ".join(kept or words)


def _words(description: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", description)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).upper()
    return re.sub(r"[^\w]|_", " ", plain).split()
