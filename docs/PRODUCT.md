# Product

## Goal
See where my money goes, from my phone, without typing expenses by hand. One user.

## What it does today
- Loads transactions from a CSV or an Enable Banking JSON file. Everything is in EUR.
- Gives each one a category, in this order: my correction, a built-in rule, "Uncategorized".
- Remembers a correction for the merchant, for past and future payments.
- Shows a month's income, expenses, balance and totals by category.
- Loading the same data again adds nothing.

## How money is counted
- **Transfers** between my own accounts are listed but are neither income nor expenses. Built-in rules
  only recognize "TRASPASO" and "OWN TRANSFER"; others need one correction.
- **Refunds** lower their category's expenses. They are not income.
- **Uncategorized** money in counts as income, and money out as an expense.
- **Pending** payments are skipped until the bank books them.

## What counts as the same merchant
Case, accents, and shop or receipt numbers are ignored. For known names (Mercadona), all shops are one
merchant. For others, the rest of the text must match, so the same shop in two cities may need two corrections.

## What counts as the same transaction
Same account, amount and direction, plus either:
- the same day, and the same bank reference or text; or
- a day at most a week away, the same reference or text, and the old day is in the loaded period but the
  payment is no longer there. This covers banks correcting a date.

Each stored payment matches only one loaded payment, so two identical coffees stay two.
Known limit: if two identical payments on one day come in separate files, each holding only one, they count as one
unless both the reference and the text differ.

## Not yet
- Connecting to a real bank or the live Enable Banking sandbox
- Notifications
- Use away from home
- Other currencies, budgets, editing single transactions
