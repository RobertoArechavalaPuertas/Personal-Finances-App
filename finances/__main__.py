"""Start the app: python -m finances [--private | --phone]"""

import argparse
import os
import secrets
import socket
import sqlite3

import uvicorn

from finances import backup, db, private
from finances.origins import uses_a_real_bank
from finances.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m finances")
    others = parser.add_mutually_exclusive_group()
    others.add_argument("--private", action="store_true",
                        help="allow your own devices, encrypted, through Tailscale")
    others.add_argument("--phone", action="store_true",
                        help="allow devices on the same Wi-Fi with a password, not encrypted: fake data only")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    path = os.environ.get("FINANCES_DB", "data/finances.db")
    try:
        backup.daily(path)
    except (OSError, sqlite3.Error) as error:
        print(f"\n  Today's backup could not be made: {error}")
    try:
        has_real_payments = _has_real_payments(path)  # opening it also updates its tables
    except db.NotMigratedError as error:
        parser.exit(1, f"\n  {error}\n")

    password = access = None
    host = "127.0.0.1"
    if args.private:
        try:
            access = private.find()
        except private.PrivateAccessError as error:
            parser.exit(1, f"\n  {error}\n")
        print(f"\n  On your devices, open: https://{access.host}")
        print(f"  The first time, also run: tailscale serve --bg {args.port}\n")
    elif args.phone:
        if has_real_payments:
            parser.exit(1, "\n  This database has your real payments, and --phone is not encrypted."
                           " Use --private. See the README.\n")
        host = "0.0.0.0"
        password = os.environ.get("FINANCES_PASSWORD")
        print(f"\n  On your phone, open: http://{_wifi_address()}:{args.port}")
        print("  User: anything")
        if password:
            print("  Password: the one in FINANCES_PASSWORD\n")
        else:
            password = secrets.token_urlsafe(9)
            print(f"  Password (new each start): {password}\n")
    else:
        print(f"\n  Open: http://localhost:{args.port}\n")
    app = create_app(path, password, private=access)
    uvicorn.run(app, host=host, port=args.port, log_level="warning")


def _has_real_payments(path: str) -> bool:
    conn = db.connect(path)
    try:
        return uses_a_real_bank(conn)
    finally:
        conn.close()


def _wifi_address() -> str:
    """This computer's address on the local network. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
        except OSError:
            return "<this computer's IP address>"


if __name__ == "__main__":
    main()
