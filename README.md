# Personal-Finances-App

A personal app to see my income and expenses from my phone, sorted into categories.
For now it uses fake data only.

## Start

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m finances
```

On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.

Open http://localhost:8000, go to **Load data** and press **Load sample data**. Then open **Dashboard**.

To use it from a phone on the same Wi-Fi, start it with `--phone`. It prints the address
and a password. Read [docs/SECURITY.md](docs/SECURITY.md) before doing this with real data.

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

## Connect a bank

For now only the Enable Banking **sandbox**, which has simulated banks, is allowed.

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
5. Start the app with an [empty database](#start-with-an-empty-database), open **Bank**, press **Connect a bank** and choose **Mock ASPSP**.
6. Press **Update payments** whenever you want the latest ones. They appear in the **Dashboard**.

## More

- [docs/PRODUCT.md](docs/PRODUCT.md): what the app does and why
- [docs/SECURITY.md](docs/SECURITY.md): rules for data and keys
- [Design](docs/superpowers/specs/2026-12-27-first-version-design.md): decisions behind this version
