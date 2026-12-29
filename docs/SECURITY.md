# Security

## Rules
1. Development uses only fake or sandbox data. Real payments stay on the owner's computer.
2. No keys, real bank files or databases in the repo. `.gitignore` blocks `data/`, `*.db`, `*.csv`, `*.pem`,
   `*.key` and `.env*`, but not JSON: never save a real bank JSON export in this folder.
3. Keys are never pasted in chat, issues or logs.
4. Bank access is read-only. The app has no payment code.
5. Nothing is made public without the owner's approval.

## What protects the data now
- Data stays in one file on this computer, `data/finances.db`. Only my user on this computer
  can read it, but it is **not encrypted**: use disk encryption.
- By default, only this computer can open the app.
- `--private` opens it to the owner's devices through Tailscale, which encrypts the connection. The app still listens only on
  this computer. It checks that Tailscale names the owner as the sender, and refuses requests from the internet (Funnel).
- `--phone` opens it to the local network and always needs a password, random at each start unless
  `FINANCES_PASSWORD` is set. Choose a long one if you set it.
- Other websites can't send changes to the app, and bank text is never run as code.
- Account numbers from Enable Banking files are not stored, only their identification hash.
  Descriptions are stored as the bank sends them and can contain names.

- A copy a day is kept in `data/backups`, the latest 14, and one before each change of the tables, with the same permissions and also not encrypted. They are on the
  same disk: they undo a mistake, but don't survive losing the computer. Any copy elsewhere must be encrypted.

## `--phone` is not encrypted
It uses HTTP, so someone on the same Wi-Fi could read the traffic, password included. The app refuses to start with it
when the database has a real bank, and refuses to connect one while using it.

## Bank connection
- The app signs in to Enable Banking with a private `.pem` key kept in `~/.finances`, outside the repo and readable only by
  the owner. If it leaks, delete the application in Enable Banking's control panel.
- It asks for permission to read payments only: no balances, no payment orders. The bank password is typed on the
  bank's side and the app never sees it.
- A connection can only be finished if it was started in this app, once, and within an hour.
- The database keeps the session id. It is useless without the key.
- **Only Kutxabank is allowed** as a real bank (`REAL_BANKS` in `finances/bank.py`).

## Real bank
- Use a new database. The app refuses to mix real payments with files or the sandbox.
- A production application activated by linking accounts can only read those accounts. Link only your own.
- The production key reads real payments: keep it out of the repo, cloud folders and chats.
- To end access: **Disconnect** in the app, or remove the application in Enable Banking's control panel.
