"""Which of the balances a bank sends says how much money there is now."""

import re

# Best first. "Available" already takes off what is held, such as a card payment not booked yet.
# Others are from another day or only informative, so they are never shown as the money there is.
AVAILABLE = ("ITAV", "CLAV", "XPCD")
BOOKED = ("ITBD", "CLBD", "VALU")


def best(items: list) -> tuple[int, bool] | None:
    """The cents, and whether they are the available balance. None if there is nothing to trust."""
    found = {}
    for item in items:
        kind = item.get("balance_type") if isinstance(item, dict) else None
        cents = _cents(item.get("balance_amount")) if isinstance(kind, str) else None
        if cents is None or kind not in AVAILABLE + BOOKED:
            continue
        day = str(item.get("reference_date") or "")
        if kind not in found or day > found[kind][0]:
            found[kind] = day, cents
    for kind in AVAILABLE + BOOKED:
        if kind in found:
            return found[kind][1], kind in AVAILABLE
    return None


def _cents(amount) -> int | None:
    """Unlike a payment's amount, it can be negative."""
    if not isinstance(amount, dict) or amount.get("currency") != "EUR":
        return None
    match = re.fullmatch(r"(-?)([0-9]{1,12})(?:\.([0-9]{1,2})0*)?", str(amount.get("amount")))
    if not match:
        return None
    cents = int(match[2]) * 100 + int((match[3] or "0").ljust(2, "0"))
    return -cents if match[1] else cents
