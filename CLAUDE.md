# Personal finances app

Single-user app: load bank transactions, categorize them, show the month on a phone.
Read `docs/PRODUCT.md` for behavior and `docs/SECURITY.md` before touching data, keys or access.

## Rules
- Work and test with fake or sandbox data only. The owner connects their real bank themselves, on their computer:
  never ask to see that data. Never commit real data, keys or databases.
- Never ask for a key in chat. Never deploy or expose anything publicly without asking.
- Bank access is read-only: no payment code.
- Totals come only from the bank's payments. Nothing may create or delete a payment, or edit its amount, date or
  text. The user only chooses its category, and which expense a refund pays back. No manual expenses.
- The owner is a data engineer: explain key decisions in plain language and ask about architecture changes.
- The owner decides the look. Read `docs/DESIGN.md` before changing a page, reuse its parts, and don't redesign unless asked.

## Commands
- Setup: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
- Run: `.venv/bin/python -m finances` (`--private` through Tailscale; `--phone` for the local Wi-Fi, fake data only)
- Before saying "done": use the `verify` skill.

## Where things are
- `finances/importers.py`: files to `Transaction`
- `finances/sync.py`: storing without duplicates
- `finances/categories.py`: built-in rules, the user's categories and choices
- `finances/db.py`: tables and migrations
- `finances/summary.py`: month totals and how they are reached
- `finances/shared.py`: linking a refund to the expense it pays back
- `finances/charts.py`: the pie charts of those totals, as SVG
- `finances/review.py`: payments whose category deserves a look; it only warns
- `finances/origins.py`: telling payments from files and from a bank apart
- `finances/enable_banking.py`: calls to the Enable Banking API
- `finances/bank.py`: connecting, updating and disconnecting a bank
- `finances/balances.py`: which of the bank's balances says how much money there is now
- `finances/updater.py`: asking the bank every 6 hours while the app is open
- `finances/inbox.py`: new payments and Bizums waiting for the user
- `finances/backup.py`: a copy of the database a day, and one before migrating or starting again
- `finances/private.py`: access from the owner's devices through Tailscale
- `finances/filters.py`: the dashboard's month, category and review list, read from the web address
- `finances/dates.py`, `finances/money.py`: how days and amounts are written, in Spanish
- `finances/web.py`: pages and access checks

## Pages
- `/` is the landing: no financial data. `/dashboard` has the month's totals, transactions and categories.
  `/analytics` has the totals by category as charts; both carry their month in the menu (`menu_month`).
  `/pays-back/<id>` links some money in to an expense. `/new` lists new payments to classify, of any month, and `/bizums` the Bizums to review. `/bank` and `/load` bring payments. `/categories` renames, changes and deletes categories.
- `/bank/callback` is registered in Enable Banking: never change it.
- After a change, redirect with `_done`, which makes the next page say what was done. Its texts are in `DONE`.
- Every page shares one menu and one background, in `base.html` and `body`. Only the landing has its own background, the navy scene of its drawing.
- No JavaScript and no external files. The Content-Security-Policy only allows the app's own styles and images.
- Charts are SVG made on the server, with classes: the policy also blocks `style` attributes. The order of the slice
  colors was checked for color blindness: check it again before changing it.
- Colors come from the variables in `:root`. Never put `--stone` text on white, or white text on `--stone`.

## Easy to get wrong
- Everything the user reads is in Spanish, also errors and the terminal. Code, comments and `docs/` are in English. Never write
  dates with `strftime` names: use `dates.py`. A payment is "movimiento", to link is "enlazar", the month's result is "balance" and
  the money in the account is "saldo".
- A rule's `group` ("Food") is an internal key in `rule_targets`, not a category name: never translate it.
- Every form of the dashboard sends its filters, so they survive a change. Totals always ignore the category filter.
- Always: balance = income − expenses − savings, and money in − money out = balance + not counted in − not counted out
  + Bizums waiting in − out.
  A `savings` category lowers the balance and is not an expense. `tests/test_totals.py` checks it.
- The money in the account comes from the bank (`bank.balances`), never from adding payments up. `summary.balance` is only the
  month's result. If reading it fails, the update still counts.
- A CSV account is its own name (`account = account_name`); a bank account never is. `origins.py` relies on it.
- `description` is the other party, and names the merchant. `payment_text` is what the payment says. Rules read both.
- A Bizum (`is_bizum`) is never sorted by a rule or by its merchant. While `is_waiting`, it is out of every total and only in `/bizums`.
- `choice_moved = 1` marks a choice the app moved: it still applies, but the user has not confirmed it.
- A database has sandbox or real payments, never both: `environments_used`. Real banks are listed in `bank.REAL_BANKS`.
- `checked_at` is written before asking the bank, so a restart never asks more than the bank allows.
- `pays_back` is set only on money in, only by the user. Such a refund takes its category from its expense in
  `summary._as_shown`, and its own `category_id` waits for when it is unlinked. Read payments with `read_transactions`.
- Every change made from a list goes back with `ListShown.again`, which keeps the place. Don't redirect by hand.
- Migrating an existing database always copies it first, and stops if it can't.
- Money is whole cents, never floats. Amounts have no sign; `direction` is `DBIT` (out) or `CRDT` (in).
- Never identify a transaction by the bank's `entry_reference` alone. It can be missing, shared or change.
- Two identical payments on one day are both real. Do not add a unique constraint to "fix" duplicates.
- Only the user's own choices are stored (`merchant_categories`, `transactions.category_id` and `pays_back`). Never save a
  category worked out from a rule.
- Category names belong to the user and can change. In code, use ids and kinds, never names.
- Tests never call the real API: use `tests/fake_enable_banking.py`, and keep it faithful to the API reference.
- The owner has a database with data. Change tables only by adding a migration at the end of `MIGRATIONS`.
