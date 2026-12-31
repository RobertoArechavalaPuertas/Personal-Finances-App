# Product

## Goal
See where my money goes, from my phone, without typing expenses by hand. One user.

Everything the user reads is in Spanish; this document names each thing in English, with its text on screen in quotes.
Amounts are written like 1.234,56 €, and dates like 3 ene 2026, whatever the language of the computer.

**Totals come only from the bank's payments.** Nothing creates or deletes a payment, or edits its amount, date or text.
I only choose its category, and which expense a refund pays back.

## What it does today
- Connects to a bank through Enable Banking: its sandbox, or Kutxabank. It brings the payments every 6 hours while the app is
  open, and when I press "Actualizar movimientos".
- Lists new payments with a suggested category, for me to confirm or change.
- Loads transactions from a CSV or an Enable Banking JSON file. Everything is in EUR.
- Lets me create, rename and delete categories from the app. Deleting one moves its payments to another I choose.
- Gives each payment a category, in this order: the one I chose for that payment, the one I chose for its
  merchant, a built-in rule, "Sin categoría" (Uncategorized). Bizums are never sorted by the app: see below.
- Lets me start again: it forgets my choices and links, after making a copy.
- Moves one payment, or every past and future payment to that merchant.
- Shows a month's income, expenses, savings and balance in the dashboard, and its totals by category as pie charts in Analytics.
- Lists the month's transactions, newest first, for all categories or only one.
- Links money I receive to the expense it pays back, so a shared expense counts only for my part.
- Shows how the month's figures are reached, and warns about payments whose category deserves a look.
- Loading the same data again adds nothing.

## Pages
- **Home** ("Inicio"): the landing. It shows no financial data.
- **Dashboard** ("Resumen"): the month, four cards (balance, income, expenses, savings), adding a category, how the figures are calculated,
  a category dropdown and transactions. On wide screens the dropdown is on the left. Income is green, expenses red, savings blue.
  Transactions are under the day they belong to.
  Choosing a category applies at once and only changes the transactions: the cards and totals always cover the month.
  In the list, money out is red with "−" and money in is green with "+", refunds included. Payments in "Not counted"
  categories, such as own transfers, have a sign but no color.
  This month, the first card shows the money in the account instead, with the month's balance below.
- **Analytics** ("Gráficos"): a month's expenses and income by category, as two pie charts. Going to the dashboard and back keeps the month.
- **New payments** ("Movimientos nuevos"): the ones to classify, of any month. Reached from the dashboard.
- **Bizums to review** ("Bizums por revisar"): the ones without a category or link yet, of any month. Reached from the dashboard.
- **Pays back an expense** ("Enlazar con un gasto"): choosing the expense that some money pays back. Reached from any money in.
- **Edit categories** ("Editar categorías"): add, rename, change how each one counts, delete. They are grouped by how they count. Reached from the category dropdown.
  "Empezar de cero" (start again) is at the end.
- **Bank** ("Banco"): connect, update and disconnect a bank.
- **Load data** ("Cargar datos"): load a file or the sample.

After a change, the next page says once what was done. Deleting a category and disconnecting a bank ask first.
How it looks is in `DESIGN.md`.

## How money is counted
The categories a new database starts with have Spanish names. When the app was translated, only the ones that still had their
original English name changed; the ones the user wrote stay.
Each category counts as an expense, as income, as savings or not at all. I can change that in the app.
- **Built-in rules** read the name of the other party first, and then what the payment says. If the other party has a
  name, what the payment says is not enough to put it in a category that is not counted: it still counts, and is listed
  to review.
- **The kind of merchant** (supermarket, restaurant...) is used when the bank sends its code (ISO 18245). It goes after the name of
  the other party and before what the payment says. Not every bank sends it, and payments already stored don't have it.
- **Transfers** between my own accounts are listed but are neither income nor expenses. Built-in rules
  only recognize "TRASPASO" and "OWN TRANSFER", when the bank gives no name for the other party or the words are in that
  name. Others need to be moved once.
- **Savings** is money I set aside in an account that is not in the app. It is not an expense, but it lowers the balance.
  Money that comes back from there lowers the savings. I decide how much to save: the app only adds up the payments in
  savings categories. No built-in rule leads to them.
- **Refunds** lower their category's expenses. They are not income.
- **Uncategorized** money in counts as income, and money out as an expense.
- **Bizums** are left out of the totals until I review them.
- **Pending** payments are skipped until the bank books them.
- **A payment without a booking date** uses its value date, or its transaction date. Without any date it is skipped,
  and the app says so.
- **Balance** is income minus expenses minus savings: the result of the month, not the money in the account.
- **In your account** ("En tu cuenta") is what the bank says there is, added up if there are several accounts. See below.

"Cómo se calcula" goes from what the bank shows to the cards. From money in and money out it takes off:
- **Bizums to review**;
- what is **not counted**;
- what went to **savings**, or came back; and
- what is **offset within a category**: money in of an expense category, such as a refund, or money out of an income
  one. It is taken off both sides, because it lowers its own category instead of adding to the other card.

So this always holds: money in − money out = income − expenses − savings + not counted in − not counted out
+ Bizums to review in − Bizums to review out.

## Charts
Analytics uses the same totals as the dashboard's cards, so refunds and linked money are already taken off, and what is not
counted doesn't appear.
- Slices go from largest to smallest, clockwise from the top. The list beside them has every category with its amount and percentage, and
  opens the dashboard with that month and category.
- With more than 8 categories, the 7 largest are drawn and the rest are one slice, "Otras categorías". The list still has them all.
- A category at zero or below can't be a slice: it is only in the list, without a percentage. The percentages are of what is
  drawn, and the page says so when a category is negative.
- Percentages are rounded to one decimal, so they may add up to 99.9% or 100.1%.
- A color goes with the position in the chart, not with the category, so it can change from month to month.

## Bizums
The bank says how much and a short text, not what a Bizum was for. So the app never guesses, sent or received.
- A Bizum is any payment with the word "Bizum" in its text, such as "Envío Bizum pádel". The sign says if I sent it or got it.
- Until I review it, it is out of income, expenses and savings. The dashboard says how many there are and how much they add up to this month.
- One I received usually pays back an expense: I link it. If it is something else, I choose a category.
- One I sent is my part of what another person paid: I choose its category.
- Each one is chosen on its own, even if I chose a category for that person's other payments. Uncategorized is not an answer: it keeps waiting.
- If some money pays back a Bizum still to review, it waits with it.

## Shared expenses
I pay a dinner of €40.00 and get €20.00 back by Bizum: my real expense is €20.00. In the money that came in, "Enlazar con un
gasto" lists what I paid from 60 days before to 7 days after, newest first, and older expenses if I ask.
- The up to 3 most likely come first: with enough left to pay back, and a word in common or at most 7 days apart. Payments go before Bizums I sent.
- Nothing is linked by itself. The app only keeps my choice: amounts, dates and texts stay as the bank sent them, and
  the links stay when the bank is updated.
- An expense can have several refunds; a refund pays back only one expense. Together they can't exceed the expense.
- The expense keeps its amount and also shows "Tu parte". Opened, it lists its refunds, each with "Desenlazar".
- A refund always has the category its expense has now, and lowers it, also in Uncategorized. It is not income, and leaves "to
  review" and the new payments. If the expense is not counted, neither is the refund. If the expense is in an income
  category, both count there: the expense lowers that income and the refund restores its part.
- Choosing a category only for the refund unlinks it. Choosing one for its whole merchant doesn't affect linked refunds.
- Unlinking gives the refund back the category it had on its own.
- Each payment counts in the month of its bank date. If the refund comes in another month, it lowers that month's
  expenses, not those of the month I paid. The page says so.

## Keeping the place in a list
After choosing a category, linking or unlinking, the list comes back to the same payment, about halfway down the screen. If it is no
longer in the list, to the next one that is left, or to the one before if there is none. Payments never open by themselves.
Near the start or the end of a page, it can't be halfway.

## Payments to review
The dashboard counts them each month and lists them with the reason. It only warns: nothing changes by itself.
- It is in Uncategorized.
- Money in of an expense category, when the text has no word for a refund (DEVOLUCION, REFUND, REEMBOLSO).
- Money out of an income category.
- It still counts, and an opposite payment of the same amount is in another account, at most 3 days away: maybe a
  transfer between my accounts. If I mark only one half as a transfer, the other is still listed.
- It still counts, but a built-in rule would leave it out for what the payment says, such as "TRASPASO", although the
  other party has a name: maybe a transfer between my accounts too.

Money linked to the expense it pays back is never listed, nor makes that expense look like a transfer.

Choosing a category by hand, for the payment or its merchant, ends the last four. If I then delete that category, or change how it counts, they can
appear again until I confirm the category.

## Starting again
In "Editar categorías". It forgets the category I chose for each payment and merchant, and the links to expenses. Payments and the list of
categories stay, so deleted categories don't come back. Nothing is asked again to the bank, which may no longer give the oldest payments.
A copy of the database is made first, named "before-start-again"; if it can't, nothing changes.

## New payments
A payment that an update brings is "to classify" until I choose its category, or accept the suggestion. These don't ask:
- the history of the first load;
- Bizums, which have their own list;
- payments to a merchant whose category I already chose; and
- payments more than 14 days older than the latest one I had: that is history the bank didn't give before.

They count in the month from the start, with the suggested category. Enable Banking does not announce payments, so they
are never instant, and only booked ones appear.

## The money in the account
The month's balance doesn't know how much there was before, so it can't say how much I have. The bank can.
- Every update also asks for each account's balance. The app keeps only the last one and shows when it was read.
- Banks send several. The app takes the available one, which already takes off what is held, or else the booked one, and
  says which. Balances of another day, or only informative, are never used.
- It is only shown this month: it says nothing about another.
- If the balance fails, the payments still arrive, and the last balance stays with its date.
- An account without a balance is named, because the sum doesn't have it.
- A bank connected before the app read balances has to be connected again once. The app says so.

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

## Copies of the database
The app keeps a copy a day of the last 14 days it was used. When a new version has to change the tables, it always makes
another copy first, named "before-update", which it never replaces or removes. The same goes for starting again. If it can't, it changes nothing, says why and
doesn't start.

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
