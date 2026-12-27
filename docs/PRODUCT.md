# Product

## Goal
See where my money goes, from my phone, without typing expenses by hand. One user.

## What it does today
- Connects to a bank through Enable Banking, sandbox only for now, and brings its payments when I press
  "Update payments".
- Loads transactions from a CSV or an Enable Banking JSON file. Everything is in EUR.
- Lets me create, rename and delete categories from the app. Deleting one moves its payments to another I choose.
- Gives each payment a category, in this order: the one I chose for that payment, the one I chose for its
  merchant, a built-in rule, "Uncategorized".
- Moves one payment, or every past and future payment to that merchant.
- Shows a month's income, expenses, balance and totals by category in the dashboard.
- Lists the month's transactions, newest first, for all categories or only one.
- Loading the same data again adds nothing.

## Pages
- **Home**: the landing. It shows no financial data.
- **Dashboard**: the month, three cards (income, expenses, balance), a category dropdown, transactions, totals by
  category, and the categories to edit. On wide screens the dropdown and the totals by category are on the left.
  Choosing a category applies at once and only changes the transactions: the cards and totals always cover the month.
  In the list, money out is red with "−" and money in is green with "+", refunds included. Payments in "Not counted"
  categories, such as own transfers, have a sign but no color.
- **Bank**: connect, update and disconnect a bank.
- **Load data**: load a file or the sample.

## How money is counted
Each category counts as an expense, as income or not at all. I can change that in the app.
- **Transfers** between my own accounts are listed but are neither income nor expenses. Built-in rules
  only recognize "TRASPASO" and "OWN TRANSFER"; others need to be moved once.
- **Refunds** lower their category's expenses. They are not income.
- **Uncategorized** money in counts as income, and money out as an expense.
- **Pending** payments are skipped until the bank books them.

## What counts as the same merchant
Case, accents, and shop or receipt numbers are ignored. For known names (Mercadona), all shops are one
merchant. For others, the rest of the text must match, so the same shop in two cities may need moving twice.

## What counts as the same transaction
Same account, amount and direction, plus either:
- the same day, and the same bank reference or text; or
- a day at most a week away, the same reference or text, and the old day is in the loaded period but the
  payment is no longer there. This covers banks correcting a date.

Each stored payment matches only one loaded payment, so two identical coffees stay two.
Known limit: if two identical payments on one day come in separate files, each holding only one, they count as one
unless both the reference and the text differ.

## How updates work
- The first update asks for the longest history the bank gives. Later ones read again from 14 days before the last
  update, to pick up corrections.
- If one account fails, the others still update, and the failed one catches up next time.
- Permission lasts up to 180 days, or less if the bank says so. Then I connect again; nothing is duplicated.
- Disconnecting ends the app's access and keeps the payments already loaded.

## Not yet
- Automatic updates
- Connecting to Kutxabank, my bank. Enable Banking
  [lists Kutxabank](https://enablebanking.com/docs/markets/es/): access is approved in the Kutxabank app.
- Notifications
- Use away from home
- Other currencies, budgets, editing a payment's date, amount or text
