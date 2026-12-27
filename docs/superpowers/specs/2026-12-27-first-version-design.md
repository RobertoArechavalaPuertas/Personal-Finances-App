# First version: design

Approved by the owner on 2026-12-27. Behavior is described in [PRODUCT.md](../../PRODUCT.md).

## Approaches considered
- **Chosen: FastAPI, SQLite and server-made pages.** One language, one data file, no cloud account.
- Streamlit: quicker to start, but clumsy on a phone.
- Next.js with a hosted database: reachable anywhere, but a second language and bank data in the cloud.

## Decisions
- **Runs on the owner's computer.** The phone connects over the same Wi-Fi.
- **Sample files now, live sandbox later.** The live sandbox needs the owner's registration and private key.
- **Matching, not a unique key.** Enable Banking says `entry_reference` is not globally unique and
  [can change after a correction](https://enablebanking.com/blog/2026/10/12/changelog-november-2026).
  In its sample file, six references are shared by many different payments. A hash of the fields would
  merge two identical real payments. So `sync.py` pairs loaded and stored payments one to one, based on
  [Enable Banking's guide](https://enablebanking.com/blog/2024/10/29/how-to-sync-account-transactions-from-open-banking-apis-without-unique-transaction-ids).
- **Bank updates run when the owner presses a button** (added with the bank connection). Nothing runs in the background,
  and no `Psu-*` headers are sent, because they need the owner's public address. Banks may then limit updates
  to about four a day.
- **Unclear cases stay separate.** If both reference and text differ, the payment is stored as new: a visible
  duplicate is better than a silently lost payment.
- **Categories are computed when reading,** so a choice for a merchant needs no update of old rows.
- **Categories are data, not code** (added after the owner tried the first version). Built-in rules point to
  a category by id, so they follow it when it is renamed, or merged into another on deletion.
