# Security

## Rules
1. Only fake or sandbox data until the real bank link is agreed.
2. No keys, real bank files or databases in the repo. `.gitignore` blocks `data/`, `*.db`, `*.csv`, `*.pem`,
   `*.key` and `.env*`, but not JSON: never save a real bank JSON export in this folder.
3. Keys are never pasted in chat, issues or logs.
4. Bank access is read-only. The app has no payment code.
5. Nothing is made public without the owner's approval.

## What protects the data now
- Data stays in one file on this computer, `data/finances.db`. Only my user on this computer
  can read it, but it is **not encrypted**: use disk encryption.
- By default, only this computer can open the app.
- `--phone` opens it to the local network and always needs a password, random at each start unless
  `FINANCES_PASSWORD` is set. Choose a long one if you set it.
- Other websites can't send changes to the app, and bank text is never run as code.
- Account numbers from Enable Banking files are not stored, only their identification hash.
  Descriptions are stored as the bank sends them and can contain names.

## Known gap: fix before real data on the phone
`--phone` uses HTTP, so someone on the same Wi-Fi could read the traffic, password included. Use it with fake data
only. A private encrypted connection, such as Tailscale, is the likely fix.

## Bank connection
- The app signs in to Enable Banking with a private `.pem` key kept in `~/.finances`, outside the repo and readable only by
  the owner. If it leaks, delete the application in Enable Banking's control panel.
- It asks for permission to read payments only: no balances, no payment orders. The bank password is typed on the
  bank's side and the app never sees it.
- A connection can only be finished if it was started in this app, once, and within an hour.
- The database keeps the session id. It is useless without the key.
- **Real banks are blocked in code** (`ALLOWED_ENVIRONMENTS` in `finances/bank.py`).

## Before allowing real banks
1. The owner has tried the sandbox and agrees.
2. The phone connection is encrypted, or `--phone` is refused while a real bank is connected.
3. Start with a new database, so fake and real payments don't mix, and have a backup plan for it. The app warns if there
   are payments from files, but it can't tell sandbox payments from real ones.
4. Register a production application and
   [link the owner's accounts](https://enablebanking.com/docs/api/linked-accounts/), which limits it to those accounts.
   Production asks for more details, such as a privacy policy address, and reportedly requires an `https` redirect URL.
   If the browser can't open that address, paste it in the app.
