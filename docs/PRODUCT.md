# Product

## Goal
See where my money goes, from my phone, without typing expenses by hand. One user.

**Totals come only from the bank's payments.** Nothing creates or deletes a payment, or edits its amount, date or text.
I only choose its category.

## What it does today
- Connects to a bank through Enable Banking: its sandbox, or Kutxabank. It brings the payments every 6 hours while the app is
  open, and when I press "Update payments".
- Lists new payments with a suggested category, for me to confirm or change.
- Loads transactions from a CSV or an Enable Banking JSON file. Everything is in EUR.
- Lets me create, rename and delete categories from the app. Deleting one moves its payments to another I choose.
- Gives each payment a category, in this order: the one I chose for that payment, the one I chose for its
  merchant, a built-in rule, "Uncategorized".
- Moves one payment, or every past and future payment to that merchant.
- Shows a month's income, expenses, balance and totals by category in the dashboard.
- Lists the month's transactions, newest first, for all categories or only one.
- Shows how the month's figures are reached, and warns about payments whose category deserves a look.
- Loading the same data again adds nothing.

## Pages
- **Home**: the landing. It shows no financial data.
- **Dashboard**: the month, three cards (income, expenses, balance), adding a category, how the figures are calculated,
  a category dropdown, transactions and totals by category. On wide screens the dropdown and the totals by category are on the left.
  Choosing a category applies at once and only changes the transactions: the cards and totals always cover the month.
  In the list, money out is red with "−" and money in is green with "+", refunds included. Payments in "Not counted"
  categories, such as own transfers, have a sign but no color.
- **New payments**: the ones to classify, of any month. Reached from the dashboard.
- **Edit categories**: rename, change how each one counts, delete. Reached from the category dropdown.
- **Bank**: connect, update and disconnect a bank.
- **Load data**: load a file or the sample.

## How money is counted
Each category counts as an expense, as income or not at all. I can change that in the app.
- **Built-in rules** read the name of the other party first, and then what the payment says. If the other party has a
  name, what the payment says is not enough to put it in a category that is not counted: it still counts, and is listed
  to review.
- **Transfers** between my own accounts are listed but are neither income nor expenses. Built-in rules
  only recognize "TRASPASO" and "OWN TRANSFER", when the bank gives no name for the other party or the words are in that
  name. Others need to be moved once.
- **Refunds** lower their category's expenses. They are not income.
- **Uncategorized** money in counts as income, and money out as an expense.
- **Pending** payments are skipped until the bank books them.
- **A payment without a booking date** uses its value date, or its transaction date. Without any date it is skipped,
  and the app says so.
- **Balance** is income minus expenses: the result of the month, not the money in the account.

"How this is calculated" goes from what the bank shows to the cards. From money in and money out it takes off:
- what is **not counted**; and
- what is **offset within a category**: money in of an expense category, such as a refund, or money out of an income
  one. It is taken off both sides, because it lowers its own category instead of adding to the other card.

So this always holds: money in − money out = balance + not counted in − not counted out.

## Payments to review
The dashboard counts them each month and lists them with the reason. It only warns: nothing changes by itself.
- It is in Uncategorized.
- Money in of an expense category, when the text has no word for a refund (DEVOLUCION, REFUND, REEMBOLSO).
- Money out of an income category.
- It still counts, and an opposite payment of the same amount is in another account, at most 3 days away: maybe a
  transfer between my accounts. If I mark only one half as a transfer, the other is still listed.
- It still counts, but a built-in rule would leave it out for what the payment says, such as "TRASPASO", although the
  other party has a name: maybe a transfer between my accounts too.

Choosing a category by hand, for the payment or its merchant, ends the last four. If I then delete that category, or change how it counts, they can
appear again until I confirm the category.

## New payments
A payment that an update brings is "to classify" until I choose its category, or accept the suggestion. These don't ask:
- the history of the first load;
- payments to a merchant whose category I already chose; and
- payments more than 14 days older than the latest one I had: that is history the bank didn't give before.

They count in the month from the start, with the suggested category. Enable Banking does not announce payments, so they
are never instant, and only booked ones appear.

## Files or a bank, not both
A CSV names an account in its own words and the bank by an identifier, so the same payment from both would count twice.
- With a bank connected, or payments from one, CSV files and the sample can't be loaded. Enable Banking JSON files can:
  they use the bank's identifier.
- With payments from a CSV or the sample, JSON files can't be loaded.
- Real and sandbox payments never share a database, and a database with a real bank takes no files.
- Before connecting a sandbox bank where there are payments from files, the app warns and suggests an empty database.

## What counts as the same merchant
Case, accents, and shop or receipt numbers are ignored, unless only the number tells who it was: "BIZUM 600111222". For known names (Mercadona), all shops are one
merchant. For others, the rest of the text must match, so the same shop in two cities may need moving twice.

## What counts as the same transaction
Same account, amount and direction, plus either:
- the same day, and the same text or bank reference, trying the text first; or
- a day at most a week away, the same reference or text, and the old day is in the loaded period but the
  payment is no longer there. This covers banks correcting a date.

Each stored payment matches only one loaded payment, so two identical coffees stay two.
Known limit: if two identical payments on one day come in separate files, each holding only one, they count as one
unless both the reference and the text differ.

## How updates work
- The app asks the bank by itself 6 hours after the last time, counting the times I press the button. If the app was
  closed or the computer asleep, it asks as soon as it is back.
- If an update fails, or the access ends within a week, the dashboard says so.
- The first update asks for the longest history the bank gives. Later ones read again from 14 days before the last
  update, to pick up corrections.
- Many banks only give the last 90 days. After a longer time without updating, the app takes what there is and says
  that some payments may be missing.
- If one account fails, the others still update, and the failed one catches up next time.
- Permission lasts up to 180 days, or less if the bank says so. Then I connect again; nothing is duplicated.
- Connecting a bank again closes the access given before.
- Disconnecting ends the app's access and keeps the payments already loaded. If Enable Banking refuses, I can remove the
  bank from the app, knowing that its access may stay open until it expires.

## Not yet
- Notifications on the phone
- Updates while my computer is off
- Other currencies, budgets, editing a payment's date, amount or text
