# Personal finances app

Single-user app: load bank transactions, categorize them, show the month on a phone.
Read `docs/PRODUCT.md` for behavior and `docs/SECURITY.md` before touching data, keys or access.

## Rules
- Fake or sandbox data only, until the owner says otherwise. Never commit real data, keys or databases.
- Never ask for a key in chat. Never deploy or expose anything publicly without asking.
- Bank access is read-only: no payment code.
- The owner is a data engineer: explain key decisions in plain language and ask about architecture changes.

## Commands
- Setup: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
- Run: `.venv/bin/python -m finances` (`--phone` for the local Wi-Fi)
- Before saying "done": use the `verify` skill.

## Where things are
- `finances/importers.py`: files to `Transaction`
- `finances/sync.py`: storing without duplicates
- `finances/categories.py`: rules and remembered corrections
- `finances/summary.py`: month totals
- `finances/web.py`: pages and access checks

## Easy to get wrong
- Money is whole cents, never floats. Amounts have no sign; `direction` is `DBIT` (out) or `CRDT` (in).
- Never identify a transaction by the bank's `entry_reference` alone. It can be missing, shared or change.
- Two identical payments on one day are both real. Do not add a unique constraint to "fix" duplicates.
- Categories are worked out when reading and never stored per transaction.
