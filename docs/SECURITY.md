# Security

## Rules
1. Only fake or sandbox data until the real bank link is agreed.
2. No keys, real bank files or databases in the repo. `.gitignore` blocks `data/`, `*.db`, `*.csv`, `*.pem`,
   `*.key` and `.env*`, but not JSON: never save a real bank JSON export in this folder.
3. Keys are never pasted in chat, issues or logs.
4. Bank access is read-only. The app has no payment code.
5. Nothing is made public without the owner's approval.

## What protects the data now
- Data stays in one file on this computer, `data/finances.db`. It is **not encrypted**: use disk encryption.
- By default, only this computer can open the app.
- `--phone` opens it to the local network and always needs a password, random at each start unless
  `FINANCES_PASSWORD` is set. Choose a long one if you set it.
- Other websites can't send changes to the app, and bank text is never run as code.
- Account numbers from Enable Banking files are not stored, only their identification hash.
  Descriptions are stored as the bank sends them and can contain names.

## Known gap: fix before real data on the phone
`--phone` uses HTTP, so someone on the same Wi-Fi could read the traffic, password included. Use it with fake data
only. A private encrypted connection, such as Tailscale, is the likely fix.

## When the real bank link is added
From the Enable Banking docs, checked on 2026-12-27:
- The app signs in with a private `.pem` key. Keep it outside the repo, readable only by the owner, and give the app
  its path. If it leaks, revoke the application in Enable Banking's control panel.
- Request account information only, never payments.
- Linking your own accounts limits the application to those accounts
  ([docs](https://enablebanking.com/docs/api/linked-accounts/)).
- Many banks allow 4 background fetches a day ([FAQ](https://enablebanking.com/docs/faq/)).
