"""The web pages: the landing, the dashboard, the bank, and loading a file."""

import base64
import binascii
import secrets
import sqlite3
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from finances import bank, categories, db
from finances.categories import KINDS, UNCATEGORIZED, CategoryError
from finances.enable_banking import EnableBanking, EnableBankingError, open_client
from finances.filters import SORTS, read_filters
from finances.importers import ImportFileError, parse
from finances.sample import sample_csv
from finances.summary import month_summary
from finances.sync import store

HERE = Path(__file__).parent
OptionalText = Annotated[str, Form()]
MAX_FILE_BYTES = 5 * 1024 * 1024
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'self'; form-action 'self';"
    " base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def money(cents: int) -> str:
    return f"{'−' if cents < 0 else ''}€{abs(cents) // 100:,}.{abs(cents) % 100:02}"


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["money"] = money


def create_app(
    db_path: str | Path,
    password: str | None = None,
    open_bank_client: Callable[[], EnableBanking] = open_client,
) -> FastAPI:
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
    def home(request: Request):
        return templates.TemplateResponse(request, "home.html", {})

    @app.get("/dashboard")
    def show_dashboard(
        request: Request, conn: Conn, month: str = "", category: str = "", sort: str = ""
    ):
        return _dashboard(request, conn, (month, category, sort))

    # Every form of the dashboard also sends its filters: month, category and sort.

    @app.post("/assign")
    def assign_category(
        conn: Conn,
        transaction_id: Annotated[int, Form()],
        category_id: Annotated[int, Form()],
        applies_to: Annotated[Literal["payment", "merchant"], Form()],
        month: OptionalText = "", category: OptionalText = "", sort: OptionalText = "",
    ):
        try:
            categories.assign(conn, transaction_id, category_id, applies_to == "merchant")
        except CategoryError as error:
            return PlainTextResponse(str(error), 400)
        filters = read_filters(month, category, sort, categories.all_categories(conn))
        still_listed = filters.category is None or filters.category.id == category_id
        place = f"t{transaction_id}" if still_listed else "transactions"
        return RedirectResponse(f"{filters.address}#{place}", 303)

    @app.get("/categories")
    def old_categories_page():
        return RedirectResponse("/dashboard#categories", 303)

    @app.post("/categories")
    def create_category(
        request: Request, conn: Conn, name: OptionalText = "", kind: OptionalText = "",
        month: OptionalText = "", category: OptionalText = "", sort: OptionalText = "",
    ):
        return _change_categories(
            request, conn, (month, category, sort), lambda: categories.create(conn, name, kind)
        )

    @app.post("/categories/{category_id}")
    def update_category(
        request: Request, conn: Conn, category_id: int,
        name: OptionalText = "", kind: OptionalText = "",
        month: OptionalText = "", category: OptionalText = "", sort: OptionalText = "",
    ):
        return _change_categories(
            request, conn, (month, category, sort),
            lambda: categories.update(conn, category_id, name, kind),
        )

    @app.post("/categories/{category_id}/delete")
    def delete_category(
        request: Request, conn: Conn, category_id: int, move_to: Annotated[int, Form()],
        month: OptionalText = "", category: OptionalText = "", sort: OptionalText = "",
    ):
        return _change_categories(
            request, conn, (month, category, sort),
            lambda: categories.delete(conn, category_id, move_to),
        )

    def bank_page(request: Request, conn: sqlite3.Connection, status: int = 200, **shown):
        try:
            open_bank_client().close()
            key_problem = None
        except EnableBankingError as error:
            key_problem = str(error)
        return templates.TemplateResponse(request, "bank.html", {
            "connections": bank.connections(conn), "key_problem": key_problem, **shown,
        }, status_code=status)

    @app.get("/bank")
    def show_bank(request: Request, conn: Conn):
        return bank_page(request, conn)

    @app.get("/bank/new")
    def choose_bank(request: Request, conn: Conn):
        try:
            with open_bank_client() as client:
                names = sorted({b.name for b in client.banks()}, key=str.casefold)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        return templates.TemplateResponse(request, "bank_new.html", {"banks": names})

    @app.post("/bank/connect")
    def connect_bank(request: Request, conn: Conn, bank_name: Annotated[str, Form(alias="bank")]):
        try:
            with open_bank_client() as client:
                address = bank.start(conn, client, bank_name)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        # A link, not a redirect: the security policy stops forms from leading to other sites.
        return templates.TemplateResponse(
            request, "bank_new.html", {"address": address, "bank": bank_name}
        )

    def finish_connection(request: Request, conn: sqlite3.Connection, code: str, state: str, error: str):
        if not code or not state:
            reason = f" The bank said: {error[:200]}" if error else ""
            return bank_page(request, conn, 400, error=f"The bank was not connected.{reason}")
        try:
            with open_bank_client() as client:
                bank.finish(conn, client, code, state)
        except EnableBankingError as problem:
            return bank_page(request, conn, 400, error=str(problem))
        return RedirectResponse("/bank", 303)

    @app.get(bank.CALLBACK_PATH)
    def return_from_bank(
        request: Request, conn: Conn, code: str = "", state: str = "", error: str = ""
    ):
        return finish_connection(request, conn, code, state, error)

    @app.post("/bank/finish")
    def return_by_hand(request: Request, conn: Conn, address: OptionalText = ""):
        """For when the browser can't open the return address: the user pastes it."""
        try:
            query = parse_qs(urlsplit(address.strip()).query)
        except ValueError:
            query = {}
        values = [query.get(name, [""])[0] for name in ("code", "state", "error")]
        return finish_connection(request, conn, *values)

    @app.post("/bank/update")
    def update_bank(request: Request, conn: Conn):
        try:
            with open_bank_client() as client:
                results = bank.update(conn, client)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        return bank_page(request, conn, results=results)

    @app.post("/bank/disconnect")
    def disconnect_bank(request: Request, conn: Conn, bank_name: Annotated[str, Form(alias="bank")]):
        try:
            with open_bank_client() as client:
                bank.disconnect(conn, client, bank_name)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        return RedirectResponse("/bank", 303)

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


def _dashboard(
    request: Request, conn: sqlite3.Connection, filter_values: tuple[str, str, str],
    category_error: str | None = None,
):
    every_category = categories.all_categories(conn)
    filters = read_filters(*filter_values, every_category)
    summary = month_summary(conn, f"{filters.month:%Y-%m}")
    latest = conn.execute("SELECT max(booking_date) FROM transactions").fetchone()[0]
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "filters": filters,
            "sorts": SORTS,
            "summary": summary,
            "transactions": filters.apply(summary.transactions),
            "latest": latest and latest[:7],
            "categories": every_category,
            "kinds": KINDS,
            "uncategorized": UNCATEGORIZED,
            "category_error": category_error,
        },
        status_code=400 if category_error else 200,
    )


def _change_categories(
    request: Request, conn: sqlite3.Connection, filter_values: tuple[str, str, str],
    change: Callable[[], None],
):
    try:
        change()
    except CategoryError as error:
        return _dashboard(request, conn, filter_values, str(error))
    filters = read_filters(*filter_values, categories.all_categories(conn))
    return RedirectResponse(f"{filters.address}#categories", 303)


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
