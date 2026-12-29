# Personal-Finances-App

A personal app to see my income and expenses from my phone, sorted into categories.
It can use sample data, a sandbox, or a real Kutxabank account.

## Start

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m finances
```

On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.

Open http://localhost:8000, go to **Load data** and press **Load sample data**. Then open **Dashboard**.

To try it from a phone on the same Wi-Fi with fake data, start it with `--phone`. It prints the address and a password.
For real data, see [Use it from your phone](#use-it-from-your-phone).

## Load a file

- **CSV** with the columns `date,description,amount,currency,account,reference`.
  Dates look like `2026-01-31`; amounts like `-12.30`, negative when you paid. `reference` can be empty.
  To see an example, run `.venv/bin/python -m finances.sample`.
- **JSON** in the format of
  [Enable Banking's sample data](https://enablebanking.com/docs/api/sandbox/).

Only EUR is supported. A file with any error is rejected whole.

Once a bank is connected, CSV files and the sample can't be loaded: the same payment would count twice.

## Start with an empty database

Do this before connecting a bank if you have loaded files or the sample. Stop the app and start it with another file:

```bash
FINANCES_DB=data/bank.db .venv/bin/python -m finances
```

Use the same command from then on. Your previous data stays in `data/finances.db`, and starting without `FINANCES_DB`
opens it again.

## Try it with a simulated bank

Do this before connecting your real one.

1. Sign up at [enablebanking.com](https://enablebanking.com/sign-in/) and open
   [API applications](https://enablebanking.com/cp/applications).
2. Add an application. Keep **Sandbox** and the option to generate the key in the browser. As redirect URL use:
   `http://localhost:8000/bank/callback`
3. Your browser downloads the key, a file named like `aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.pem`. Keep its name and
   never share it. On a Mac, move it out of Downloads and make it readable only by you:

   ```bash
   mkdir -p ~/.finances && mv ~/Downloads/*-*-*-*-*.pem ~/.finances/ && chmod 600 ~/.finances/*.pem
   ```
4. In the control panel, add some payments in EUR to the
   [Mock ASPSP](https://enablebanking.com/docs/api/sandbox/), the simulated bank.
5. Start the app with an [empty database](#start-with-an-empty-database), open **Bank**,
   press **Connect a bank** and choose **Mock ASPSP**.
6. Press **Update payments**. This first time brings the history. Payments that arrive later appear in the **Dashboard** as
   "new payments to classify": add one in the Mock ASPSP and press the button again to see it.

## Connect your real bank

Only Kutxabank is allowed. Your payments stay on this computer.

1. Read [docs/SECURITY.md](docs/SECURITY.md), and turn on disk encryption: FileVault on a Mac.
2. In [API applications](https://enablebanking.com/cp/applications), add an application and choose **Production**. Use the same
   redirect URL as before. If it must start with `https`, set up [your phone](#use-it-from-your-phone) first and use
   `https://<name that --private prints>/bank/callback`.
3. It asks for a description, a contact email and links to a privacy policy and terms of service. Enable Banking says it
   [doesn't check them](https://enablebanking.com/docs/faq/) for an application activated by linking your own accounts.
4. Press **Activate by linking accounts** and link each account you want to see.
5. Keep the new key apart from the sandbox one. Replace the name with the one of your file:

   ```bash
   mkdir -p ~/.finances/real && mv ~/Downloads/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.pem ~/.finances/real/ && chmod 600 ~/.finances/real/*.pem
   ```
6. Start the app with that key and a new database, and always use this command from then on:

   ```bash
   FINANCES_KEY="$(ls ~/.finances/real/*.pem)" FINANCES_DB=data/kutxabank.db .venv/bin/python -m finances
   ```
7. Open **Bank**, press **Connect a bank**, choose **Kutxabank** and approve it in the Kutxabank app. Open that app yourself:
   the browser doesn't do it. If the last page can't be opened, copy its address and paste it in the app.
8. The history loads in the next minute, or when you press **Update payments**. Do it within the hour: later, many banks only
   give 90 days.

While the app is open it asks the bank every 6 hours. Access lasts up to 180 days; the dashboard says when to renew it.

## Use it from your phone

[Tailscale](https://tailscale.com/download) connects your own devices privately, with encryption.

1. Install it on this computer and on the phone, and sign in with the same account on both.
2. Start the app as always, adding `--private`. It prints the address for the phone.
3. The first time, with the app open, run this in another terminal. If it asks you to turn on HTTPS, follow its link:

   ```bash
   tailscale serve --bg 8000
   ```

Never use `tailscale funnel`: it opens an address to the internet. The app refuses those visits.

## Go back to a backup

The app keeps a copy a day of the last 14 days it was used, in a `backups` folder next to
the database, and one named `before-update` each time a new version changes its tables. Stop the app, keep the current file under another
name and copy the backup in its place. For example:

```bash
mv data/kutxabank.db data/kutxabank-before.db && cp data/backups/kutxabank-2027-01-15.db data/kutxabank.db
```

## More

- [docs/PRODUCT.md](docs/PRODUCT.md): what the app does and why
- [docs/SECURITY.md](docs/SECURITY.md): rules for data and keys
- [Design](docs/superpowers/specs/2026-12-27-first-version-design.md): decisions behind this version
