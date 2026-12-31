import pytest

from finances import categories
from finances.categories import RULES, Categorizer, CategoryError, merchant_of
from finances.importers import Transaction
from finances.sync import store


def add(conn, *descriptions):
    """Store one payment per description and return their ids."""
    start = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    store(conn, [
        Transaction("main", "Main", "2026-01-05", start + n, "DBIT", text)
        for n, text in enumerate(descriptions, start=1)
    ])
    ids = [row[0] for row in conn.execute("SELECT id FROM transactions ORDER BY id")]
    return ids[start:]


def category_of(conn, transaction_id):
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
    return Categorizer(conn).category_of(row["description"], row["category_id"]).name


def by_name(conn, name):
    return next(c.id for c in categories.all_categories(conn) if c.name == name)


@pytest.mark.parametrize(
    "text, category",
    [
        ("COMPRA MERCADONA 1234 MADRID", "Comida"),
        ("Farmacia Núñez", "Salud"),
        ("NOMINA ACME SL", "Nómina"),
        ("TRASPASO A CUENTA AHORRO", "Traspasos"),
        ("AMAZON PRIME", "Suscripciones"),  # the longer rule wins
        ("AMAZON MARKETPLACE", "Compras"),
        ("LIDLER BOOKS", "Sin categoría"),  # a rule matches whole words only
        ("SOMETHING NEW", "Sin categoría"),
        ("", "Sin categoría"),
    ],
)
def test_rules(conn, text, category):
    assert category_of(conn, *add(conn, text)) == category


def test_every_rule_leads_to_a_category(conn):
    targets = {row[0] for row in conn.execute("SELECT rule_group FROM rule_targets")}
    assert {rule.group for rule in RULES} == targets


def test_merchant_ignores_shop_numbers_accents_and_case():
    assert merchant_of("Panadería Sol 0012") == merchant_of("PANADERIA SOL 99")
    assert merchant_of("COMPRA MERCADONA 1 MADRID") == merchant_of("MERCADONA VALENCIA")


def test_people_paid_the_same_way_are_different_merchants():
    assert merchant_of("BIZUM ANA") != merchant_of("BIZUM LUIS")


def test_whole_merchant_applies_to_past_and_future_payments(conn):
    first, second, other = add(conn, "TALLER SOL 1", "TALLER SOL 2", "TALLER LUNA")
    categories.assign(conn, second, by_name(conn, "Transporte"), whole_merchant=True)
    [later] = add(conn, "TALLER SOL 3")
    assert [category_of(conn, i) for i in (first, second, later)] == ["Transporte"] * 3
    assert category_of(conn, other) == "Sin categoría"


def test_moving_one_payment_leaves_the_others(conn):
    first, second = add(conn, "MERCADONA 1", "MERCADONA 2")
    categories.assign(conn, first, by_name(conn, "Casa"), whole_merchant=False)
    assert [category_of(conn, i) for i in (first, second)] == ["Casa", "Comida"]


def test_a_single_choice_survives_a_later_merchant_choice(conn):
    first, second = add(conn, "MERCADONA 1", "MERCADONA 2")
    categories.assign(conn, first, by_name(conn, "Casa"), whole_merchant=False)
    categories.assign(conn, second, by_name(conn, "Compras"), whole_merchant=True)
    assert [category_of(conn, i) for i in (first, second)] == ["Casa", "Compras"]


def test_merchant_choice_replaces_that_payments_single_choice(conn):
    [payment] = add(conn, "MERCADONA 1")
    categories.assign(conn, payment, by_name(conn, "Casa"), whole_merchant=False)
    categories.assign(conn, payment, by_name(conn, "Compras"), whole_merchant=True)
    assert category_of(conn, payment) == "Compras"


def test_loading_again_keeps_a_single_choice(conn):
    [payment] = add(conn, "MERCADONA 1")
    categories.assign(conn, payment, by_name(conn, "Casa"), whole_merchant=False)
    store(conn, [Transaction("main", "Main", "2026-01-05", 1, "DBIT", "MERCADONA 1", "new ref")])
    assert category_of(conn, payment) == "Casa"


def test_payment_without_text_can_only_be_moved_alone(conn):
    [payment] = add(conn, "")
    with pytest.raises(CategoryError):
        categories.assign(conn, payment, by_name(conn, "Comida"), whole_merchant=True)
    categories.assign(conn, payment, by_name(conn, "Comida"), whole_merchant=False)
    assert category_of(conn, payment) == "Comida"


def test_unknown_payment_or_category(conn):
    [payment] = add(conn, "SHOP")
    for transaction_id, category_id in ((999, by_name(conn, "Comida")), (payment, 999)):
        for whole_merchant in (True, False):
            with pytest.raises(CategoryError):
                categories.assign(conn, transaction_id, category_id, whole_merchant)


def test_create_and_use_my_own_category(conn):
    categories.create(conn, "  Escapadas   Donosti ", "expense")
    [payment] = add(conn, "HOTEL X")
    categories.assign(conn, payment, by_name(conn, "Escapadas Donosti"), whole_merchant=True)
    assert category_of(conn, payment) == "Escapadas Donosti"


@pytest.mark.parametrize(
    "name, kind",
    [("", "expense"), ("  ", "expense"), ("x" * 41, "expense"), ("cOMIDa", "expense"),
     ("New", "nope"), ("New", "uncategorized")],
)
def test_bad_categories_are_refused(conn, name, kind):
    with pytest.raises(CategoryError):
        categories.create(conn, name, kind)
    with pytest.raises(CategoryError):
        categories.update(conn, by_name(conn, "Casa"), name, kind)


def test_accented_names_are_compared_ignoring_case(conn):
    categories.create(conn, "Ocio Único", "expense")
    with pytest.raises(CategoryError):
        categories.create(conn, "OCIO ÚNICO", "expense")


def test_renaming_keeps_rules_and_choices(conn):
    ruled, chosen = add(conn, "MERCADONA", "KIOSCO")
    food = by_name(conn, "Comida")
    categories.assign(conn, chosen, food, whole_merchant=True)
    categories.update(conn, food, "Supermercado", "expense")
    assert [category_of(conn, i) for i in (ruled, chosen)] == ["Supermercado"] * 2
    categories.update(conn, food, "SUPERMERCADO", "expense")  # changing only the case is fine


def test_deleting_moves_everything_to_the_chosen_category(conn):
    ruled, merchant, single = add(conn, "MERCADONA", "KIOSCO", "ZARA")
    food, home = by_name(conn, "Comida"), by_name(conn, "Casa")
    categories.assign(conn, merchant, food, whole_merchant=True)
    categories.assign(conn, single, food, whole_merchant=False)
    categories.delete(conn, food, move_to=home)
    assert [category_of(conn, i) for i in (ruled, merchant, single)] == ["Casa"] * 3
    assert "Comida" not in [c.name for c in categories.all_categories(conn)]


def test_uncategorized_cannot_be_changed_or_deleted(conn):
    uncategorized, food = by_name(conn, "Sin categoría"), by_name(conn, "Comida")
    with pytest.raises(CategoryError):
        categories.update(conn, uncategorized, "Other", "expense")
    with pytest.raises(CategoryError):
        categories.delete(conn, uncategorized, move_to=food)


def test_delete_needs_another_existing_category(conn):
    food = by_name(conn, "Comida")
    for target in (food, 999):
        with pytest.raises(CategoryError):
            categories.delete(conn, food, move_to=target)
    with pytest.raises(CategoryError):
        categories.delete(conn, 999, move_to=food)


@pytest.mark.parametrize("one, other", [
    ("PAGO 600111222", "PAGO 600333444"),
    ("Transferencia recibida de 600 111 222", "Transferencia recibida de 600 333 444"),
    ("TRANSFERENCIA A ES1200000001", "TRANSFERENCIA A ES1200000002"),
])
def test_numbers_tell_people_apart_when_there_is_no_name(conn, one, other):
    first, second = add(conn, one, other)
    categories.assign(conn, first, by_name(conn, "Casa"), whole_merchant=True)
    assert [category_of(conn, i) for i in (first, second)] == ["Casa", "Sin categoría"]


def test_numbers_are_still_ignored_next_to_a_name():
    assert merchant_of("BIZUM ANA 600111222") == merchant_of("BIZUM ANA 1")
    assert merchant_of("COMPRA TARJETA 1234 TALLER SOL") == merchant_of("COMPRA TARJETA 5678 TALLER SOL")
