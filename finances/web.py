"""The web pages: the landing, the dashboard, the bank, and loading a file."""

import base64
import binascii
import secrets
import sqlite3
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from finances import bank, categories, db, inbox
from finances.categories import KINDS, UNCATEGORIZED, CategoryError
from finances.enable_banking import EnableBanking, EnableBankingError, open_client
from finances.filters import Filters, read_filters
from finances.importers import ImportFileError, parse
from finances.origins import file_payments, uses_a_bank, uses_a_real_bank
from finances.private import PrivateAccess, is_forwarded
from finances.review import to_review
from finances.sample import sample_csv
from finances.summary import month_summary
from finances.sync import store
from finances.updater import Updater

HERE = Path(__file__).parent
OptionalText = Annotated[str, Form()]
FilterValues = tuple[str, str, str]  # month, category and show, as they came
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


def short_date(day: str) -> str:
    booked = date.fromisoformat(day)
    return f"{booked.day} {booked:%b}"


def asked_filters(month: str = "", category: str = "", show: str = "") -> FilterValues:
    return month, category, show


def sent_filters(
    month: OptionalText = "", category: OptionalText = "", show: OptionalText = ""
) -> FilterValues:
    """Every form of the dashboard also sends its filters, so they survive a change."""
    return month, category, show


Asked = Annotated[FilterValues, Depends(asked_filters)]
Sent = Annotated[FilterValues, Depends(sent_filters)]

templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["money"] = money
templates.env.filters["short_date"] = short_date
templates.env.filters["signed_money"] = lambda cents: f"{'+' if cents > 0 else ''}{money(cents)}"


def create_app(
    db_path: str | Path,
    password: str | None = None,
    open_bank_client: Callable[[], EnableBanking] = open_client,
    private: PrivateAccess | None = None,
) -> FastAPI:
    """Without a password or private access, the app only answers to this computer."""
    updater = Updater(db_path, open_bank_client)

    @asynccontextmanager
    async def while_open(app: FastAPI) -> AsyncIterator[None]:
        updater.start()
        yield
        updater.stop()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=while_open)
    app.mount("/static", StaticFiles(directory=HERE / "static"))

    @app.middleware("http")
    async def protect(request: Request, call_next):
        response = _refusal(request, password, private) or await call_next(request)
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
    def show_dashboard(request: Request, conn: Conn, asked: Asked):
        filters = _filters(conn, asked)
        month = f"{filters.month:%Y-%m}"
        summary = month_summary(conn, month)
        reasons = to_review(conn, month, summary.transactions)
        latest = conn.execute("SELECT max(booking_date) FROM transactions").fetchone()[0]
        return templates.TemplateResponse(request, "dashboard.html", {
            "filters": filters,
            "summary": summary,
            "reasons": reasons,
            "transactions": filters.apply(summary.transactions, reasons),
            "latest": latest and filters.in_month(latest[:7]),
            "categories": categories.all_categories(conn),
            "new_count": inbox.count(conn),
            "bank_problems": [c.problem for c in bank.connections(conn) if c.problem],
        })

    @app.get("/new")
    def show_new_payments(request: Request, conn: Conn):
        return templates.TemplateResponse(request, "new.html", {
            "transactions": inbox.new_payments(conn),
            "categories": categories.all_categories(conn),
            "uncategorized": UNCATEGORIZED,
        })

    @app.post("/new/confirm")
    def confirm_new_payments(conn: Conn, up_to: Annotated[int, Form()]):
        inbox.confirm(conn, up_to)
        return RedirectResponse("/new", 303)

    @app.post("/assign")
    def assign_category(
        conn: Conn,
        transaction_id: Annotated[int, Form()],
        category_id: Annotated[int, Form()],
        applies_to: Annotated[Literal["payment", "merchant"], Form()],
        sent: Sent,
        back: OptionalText = "",
    ):
        try:
            categories.assign(conn, transaction_id, category_id, applies_to == "merchant")
        except CategoryError as error:
            return PlainTextResponse(str(error), 400)
        if back == "new":
            return RedirectResponse("/new", 303)
        filters = _filters(conn, sent)
        still_listed = not filters.review and (
            filters.category is None or filters.category.id == category_id
        )
        place = f"t{transaction_id}" if still_listed else "transactions"
        return RedirectResponse(f"{filters.address}#{place}", 303)

    @app.get("/categories")
    def edit_categories(request: Request, conn: Conn, asked: Asked):
        return _edit_categories(request, conn, asked)

    @app.post("/categories")
    def create_category(
        request: Request, conn: Conn, sent: Sent, name: OptionalText = "", kind: OptionalText = ""
    ):
        try:
            categories.create(conn, name, kind)
        except CategoryError as error:
            return templates.TemplateResponse(request, "category_new.html", {
                "filters": _filters(conn, sent), "error": str(error), "name": name, "kind": kind,
            }, status_code=400)
        return RedirectResponse(_filters(conn, sent).address, 303)

    @app.post("/categories/{category_id}")
    def update_category(
        request: Request, conn: Conn, category_id: int, sent: Sent,
        name: OptionalText = "", kind: OptionalText = "",
    ):
        try:
            categories.update(conn, category_id, name, kind)
        except CategoryError as error:
            return _edit_categories(request, conn, sent, str(error))
        return RedirectResponse(_filters(conn, sent).edit_categories, 303)

    @app.post("/categories/{category_id}/delete")
    def delete_category(
        request: Request, conn: Conn, category_id: int, sent: Sent,
        move_to: Annotated[int, Form()],
    ):
        try:
            categories.delete(conn, category_id, move_to)
        except CategoryError as error:
            return _edit_categories(request, conn, sent, str(error))
        return RedirectResponse(_filters(conn, sent).edit_categories, 303)

    def bank_page(request: Request, conn: sqlite3.Connection, status: int = 200, **shown):
        try:
            open_bank_client().close()
            key_problem = None
        except EnableBankingError as error:
            key_problem = str(error)
        return templates.TemplateResponse(request, "bank.html", {
            "connections": bank.connections(conn), "key_problem": key_problem,
            "file_payments": file_payments(conn), "new_count": inbox.count(conn),
            "real_bank": uses_a_real_bank(conn), **shown,
        }, status_code=status)

    @app.get("/bank")
    def show_bank(request: Request, conn: Conn):
        return bank_page(request, conn)

    @app.get("/bank/new")
    def choose_bank(request: Request, conn: Conn):
        try:
            with open_bank_client() as client:
                names = bank.names(client)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        return templates.TemplateResponse(
            request, "bank_new.html", {"banks": names, "file_payments": file_payments(conn)}
        )

    @app.post("/bank/connect")
    def connect_bank(
        request: Request, conn: Conn, bank_name: Annotated[str, Form(alias="bank")],
        anyway: OptionalText = "",
    ):
        # Checked here too: a file may have been loaded after the page was opened.
        if anyway != "yes" and (mixed := file_payments(conn)):
            return templates.TemplateResponse(
                request, "bank_new.html", {"banks": [bank_name], "file_payments": mixed},
                status_code=409,
            )
        try:
            with open_bank_client() as client:
                address = bank.start(
                    conn, client, bank_name, request.headers.get("host", ""), allow_real=password is None
                )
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
                warning = bank.finish(conn, client, code, state)
        except EnableBankingError as problem:
            return bank_page(request, conn, 400, error=str(problem))
        if warning:
            return bank_page(request, conn, error=warning)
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
            results = updater.update_now(conn)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error))
        return bank_page(request, conn, results=results)

    @app.post("/bank/disconnect")
    def disconnect_bank(request: Request, conn: Conn, bank_name: Annotated[str, Form(alias="bank")]):
        try:
            with open_bank_client() as client:
                bank.disconnect(conn, client, bank_name)
        except EnableBankingError as error:
            return bank_page(request, conn, 502, error=str(error), not_closed=bank_name)
        return RedirectResponse("/bank", 303)

    @app.post("/bank/forget")
    def forget_bank(conn: Conn, bank_name: Annotated[str, Form(alias="bank")]):
        bank.forget(conn, bank_name)
        return RedirectResponse("/bank", 303)

    @app.get("/load")
    def load_page(request: Request, conn: Conn):
        return _load_page(request, conn)

    @app.post("/load")
    def load_file(request: Request, conn: Conn, file: UploadFile | None = None):
        if file is None or not file.filename:
            return _load_error(request, conn, "Choose a file first.")
        raw = file.file.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            return _load_error(request, conn, "The file is larger than 5 MB.")
        return _load(request, conn, file.filename, raw)

    @app.post("/load-sample")
    def load_sample(request: Request, conn: Conn):
        return _load(request, conn, "sample.csv", sample_csv(date.today()).encode())

    return app


def _filters(conn: sqlite3.Connection, values: FilterValues) -> Filters:
    return read_filters(*values, categories.all_categories(conn))


def _edit_categories(
    request: Request, conn: sqlite3.Connection, filter_values: FilterValues, error: str | None = None
):
    return templates.TemplateResponse(request, "categories.html", {
        "filters": _filters(conn, filter_values),
        "categories": categories.all_categories(conn),
        "kinds": KINDS,
        "uncategorized": UNCATEGORIZED,
        "error": error,
    }, status_code=400 if error else 200)


def _load(request: Request, conn: sqlite3.Connection, filename: str, raw: bytes):
    if uses_a_real_bank(conn):
        return _load_error(request, conn, "Nothing was loaded. This database is only for your real bank.")
    is_from_a_bank = filename.lower().endswith(".json")
    if uses_a_bank(conn) and not is_from_a_bank:
        return _load_error(request, conn, "Nothing was loaded. This app already uses a bank.")
    if is_from_a_bank and (mixed := file_payments(conn)):
        return _load_page(
            request, conn, 400, error="Nothing was loaded. There are payments from a CSV or the sample.",
            file_payments=mixed,
        )
    try:
        parsed = parse(filename, raw)
    except ImportFileError as error:
        return _load_error(request, conn, f"Nothing was loaded. {error}")
    result = store(conn, parsed.transactions)
    return _load_page(request, conn, result=result, parsed=parsed)


def _load_error(request: Request, conn: sqlite3.Connection, message: str):
    return _load_page(request, conn, 400, error=message)


def _load_page(request: Request, conn: sqlite3.Connection, status: int = 200, **shown):
    return templates.TemplateResponse(request, "load.html", {
        "uses_a_bank": uses_a_bank(conn), "real_bank": uses_a_real_bank(conn),
        "has_file_payments": bool(file_payments(conn)), **shown,
    }, status_code=status)


def _refusal(request: Request, password: str | None, private: PrivateAccess | None):
    """Return an error response for a request that must not go through, or None."""
    host = request.headers.get("host", "")
    if private is not None and is_forwarded(request.headers):
        if not private.allows(request.headers):
            return PlainTextResponse("Only the owner's devices can open this.", 403)
    elif password is None:
        if is_forwarded(request.headers) or urlsplit(f"//{host}").hostname not in ("localhost", "127.0.0.1"):
            return PlainTextResponse("To use the app from other devices, see the README.", 400)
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
