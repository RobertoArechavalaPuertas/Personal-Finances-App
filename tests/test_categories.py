import pytest

from finances.categories import CATEGORIES, RULES, categorize, merchant_of, remember


@pytest.mark.parametrize(
    "text, category",
    [
        ("COMPRA MERCADONA 1234 MADRID", "Food"),
        ("Farmacia Núñez", "Health"),
        ("NOMINA ACME SL", "Salary"),
        ("TRASPASO A CUENTA AHORRO", "Transfers"),
        ("LIDLER BOOKS", "Uncategorized"),  # a rule matches whole words only
        ("SOMETHING NEW", "Uncategorized"),
        ("", "Uncategorized"),
    ],
)
def test_rules(text, category):
    assert categorize(text, {}) == category


def test_longer_rule_wins():
    assert categorize("AMAZON PRIME", {}) == "Subscriptions"
    assert categorize("AMAZON MARKETPLACE", {}) == "Shopping"


def test_every_rule_uses_a_known_category():
    assert {rule.category for rule in RULES} <= set(CATEGORIES)


def test_merchant_ignores_shop_numbers_accents_and_case():
    assert merchant_of("Panadería Sol 0012") == merchant_of("PANADERIA SOL 99")
    assert merchant_of("COMPRA MERCADONA 1 MADRID") == merchant_of("MERCADONA VALENCIA")


def test_people_paid_the_same_way_are_different_merchants():
    assert merchant_of("BIZUM ANA") != merchant_of("BIZUM LUIS")


def test_correction_is_remembered_for_the_merchant(conn):
    corrections = remember(conn, "TALLER SOL 12", "Food")
    assert categorize("TALLER SOL 99", corrections) == "Food"
    assert categorize("TALLER LUNA", corrections) == "Uncategorized"


def test_correction_beats_the_rule_and_can_change(conn):
    remember(conn, "MERCADONA 1", "Home")
    assert categorize("MERCADONA 2", remember(conn, "MERCADONA 3", "Shopping")) == "Shopping"


def test_correction_can_go_back_to_uncategorized(conn):
    assert categorize("MERCADONA", remember(conn, "MERCADONA", "Uncategorized")) == "Uncategorized"


@pytest.mark.parametrize("text, category", [("MERCADONA", "Nope"), ("", "Food")])
def test_bad_corrections_are_refused(conn, text, category):
    with pytest.raises(ValueError):
        remember(conn, text, category)
