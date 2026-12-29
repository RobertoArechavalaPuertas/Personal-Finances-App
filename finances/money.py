"""How an amount is written. Amounts are always whole cents."""


def money(cents: int) -> str:
    return f"{'−' if cents < 0 else ''}€{abs(cents) // 100:,}.{abs(cents) % 100:02}"
