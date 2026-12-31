"""How an amount is written. Amounts are always whole cents."""


def money(cents: int) -> str:
    """Like "1.234,56 €". The space never breaks, so the sign stays with its number."""
    euros = f"{abs(cents) // 100:,}".replace(",", ".")
    return f"{'−' if cents < 0 else ''}{euros},{abs(cents) % 100:02}\N{NO-BREAK SPACE}€"
