"""Start the real app with an empty temporary database and use it once.

Checks what the unit tests can't: that the server starts, serves its files and
keeps data between requests. Fails with an error if anything is wrong.
"""

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://localhost:{port}"

    def call(path: str, form: dict | None = None) -> str:
        data = None if form is None else urllib.parse.urlencode(form).encode()
        with urllib.request.urlopen(base + path, data, timeout=5) as response:
            return response.read().decode()

    with tempfile.TemporaryDirectory() as folder:
        server = subprocess.Popen(
            [sys.executable, "-m", "finances", "--port", str(port)],
            cwd=ROOT, env=os.environ | {"FINANCES_DB": f"{folder}/smoke.db"},
        )
        try:
            wait_until_up(server, base)
            assert "color-scheme" in call("/static/style.css")
            home = call("/")
            assert "Cuentas claras" in home and 'href="/dashboard"' in home, "no landing page"
            image = re.search(r'<img src="([^"]+)"', home)[1]
            with urllib.request.urlopen(base + image, timeout=5) as response:
                assert response.headers["Content-Type"] == "image/webp", "no landing image"
            first = re.search(r"(\d+) nuevos, 0 ya estaban", call("/load-sample", {}))
            assert first and int(first[1]) > 0, "first load added nothing"
            assert f"0 nuevos, {first[1]} ya estaban" in call("/load-sample", {}), "duplicates!"
            print(f"Loaded {first[1]} sample transactions; loading again added 0.")

            page = call("/categories", {"name": "Smoke test", "kind": "expense"})
            category = re.search(r'<option value="(\d+)">Smoke test</option>', page)[1]
            payment = re.search(r'name="transaction_id" value="(\d+)"', call("/dashboard"))[1]
            call("/assign", {
                "transaction_id": payment, "category_id": category, "applies_to": "payment",
            })
            assert '<span class="category">Smoke test</span>' in call("/dashboard"), "choice not kept"
            print("Created a category and moved a payment to it.")
            assert "No hay nada nuevo por clasificar" in call("/new")
            assert [p.name[:6] for p in Path(folder, "backups").iterdir()] == ["smoke-"], "no backup"
        finally:
            server.terminate()
            server.wait(10)
    print("Smoke check passed.")


def wait_until_up(server: subprocess.Popen, base: str) -> None:
    for _ in range(100):
        if server.poll() is not None:
            sys.exit("The server stopped while starting.")
        try:
            urllib.request.urlopen(base, timeout=1).close()
            return
        except urllib.error.URLError:
            time.sleep(0.1)
    sys.exit("The server did not start in 10 seconds.")


if __name__ == "__main__":
    main()
