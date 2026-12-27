"""The web pages: the month, and loading a file."""

import base64
import binascii
import re
import secrets
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from finances import db
from finances.categories import CATEGORIES, remember
from finances.importers import ImportFileError, parse
from finances.sample import sample_csv
from finances.summary import month_summary
from finances.sync import store

HERE = Path(__file__).parent
MAX_FILE_BYTES = 5 * 1024 * 1024
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self';"
    " base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def money(cents: int) -> str:
    return f"{'−' if cents < 0 else ''}€{abs(cents) // 100:,}.{abs(cents) % 100:02}"


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["money"] = money


def create_app(db_path: str | Path, password: str | None = None) -> FastAPI:
    """Without a password, the app only answers to addresses of this computer."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"))

    @app.middleware("http")
    async def protect(request: Request, call_next):
        response = _refusal(request, password) or await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def connection() -> Iterator[sqlite3.Connection]:
        conn = db.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Annotated[sqlite3.Connection, Depends(connection)]

    @app.get("/")
    def month_page(request: Request, conn: Conn, month: str = ""):
        current = _parse_month(month) or date.today().replace(day=1)
        latest = conn.execute("SELECT max(booking_date) FROM transactions").fetchone()[0]
        return templates.TemplateResponse(request, "month.html", {
            "summary": month_summary(conn, f"{current:%Y-%m}"),
            "month": f"{current:%Y-%m}",
            "title": f"{current:%B %Y}",
            "previous": f"{current - timedelta(days=1):%Y-%m}",
            "next": f"{current + timedelta(days=31):%Y-%m}",
            "latest": latest and latest[:7],
            "categories": CATEGORIES,
        })

    @app.post("/category")
    def correct_category(
        conn: Conn,
        transaction_id: Annotated[int, Form()],
        category: Annotated[str, Form()],
        month: Annotated[str, Form()] = "",
    ):
        row = conn.execute(
            "SELECT description FROM transactions WHERE id = ?", (transaction_id,)
        ).fetchone()
        if row is None:
            return PlainTextResponse("That transaction does not exist.", 400)
        try:
            remember(conn, row["description"], category)
        except ValueError as error:
            return PlainTextResponse(str(error), 400)
        shown = _parse_month(month) or date.today()
        return RedirectResponse(f"/?month={shown:%Y-%m}#t{transaction_id}", 303)

    @app.get("/load")
    def load_page(request: Request):
        return templates.TemplateResponse(request, "load.html", {})

    @app.post("/load")
    def load_file(request: Request, conn: Conn, file: UploadFile | None = None):
        if file is None or not file.filename:
            return _load_error(request, "Choose a file first.")
        raw = file.file.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            return _load_error(request, "The file is larger than 5 MB.")
        return _load(request, conn, file.filename, raw)

    @app.post("/load-sample")
    def load_sample(request: Request, conn: Conn):
        return _load(request, conn, "sample.csv", sample_csv(date.today()).encode())

    return app


def _load(request: Request, conn: sqlite3.Connection, filename: str, raw: bytes):
    try:
        parsed = parse(filename, raw)
    except ImportFileError as error:
        return _load_error(request, f"Nothing was loaded. {error}")
    result = store(conn, parsed.transactions)
    return templates.TemplateResponse(
        request, "load.html", {"result": result, "pending": parsed.pending}
    )


def _load_error(request: Request, message: str):
    return templates.TemplateResponse(request, "load.html", {"error": message}, status_code=400)


def _parse_month(text: str) -> date | None:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", text):
        return None
    return date.fromisoformat(f"{text}-01")


def _refusal(request: Request, password: str | None):
    """Return an error response for a request that must not go through, or None."""
    host = request.headers.get("host", "")
    if password is None:
        if urlsplit(f"//{host}").hostname not in ("localhost", "127.0.0.1"):
            return PlainTextResponse("Start the app with --phone to use it from other devices.", 400)
    elif not _password_is_right(request.headers.get("authorization", ""), password):
        return PlainTextResponse(
            "Password needed.", 401, {"WWW-Authenticate": 'Basic realm="Finances", charset="UTF-8"'}
        )
    # Browsers name the sending site on every form post, so other sites can be refused.
    origin = request.headers.get("origin")
    if request.method != "GET" and origin is not None and urlsplit(origin).netloc != host:
        return PlainTextResponse("This request came from another website.", 403)
    return None


def _password_is_right(header: str, password: str) -> bool:
    scheme, _, encoded = header.partition(" ")
    try:
        _, _, given = base64.b64decode(encoded, validate=True).partition(b":")
    except (binascii.Error, ValueError):
        return False
    return scheme.lower() == "basic" and secrets.compare_digest(given, password.encode())
