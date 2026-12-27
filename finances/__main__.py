"""Start the app: python -m finances [--phone]"""

import argparse
import os
import secrets
import socket

import uvicorn

from finances.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m finances")
    parser.add_argument("--phone", action="store_true",
                        help="allow devices on the same Wi-Fi, protected by a password")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    password = None
    host = "127.0.0.1"
    if args.phone:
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
    app = create_app(os.environ.get("FINANCES_DB", "data/finances.db"), password)
    uvicorn.run(app, host=host, port=args.port, log_level="warning")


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
