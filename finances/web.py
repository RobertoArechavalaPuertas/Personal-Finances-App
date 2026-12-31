"""The web pages: the landing, the dashboard, the bank, and loading a file."""

import base64
import binascii
import secrets
import sqlite3
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import Depends, FastAPI, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from finances import bank, categories, db, inbox, shared
from finances.categories import KINDS, UNCATEGORIZED, CategoryError
from finances.charts import pie
from finances.enable_banking import EnableBanking, EnableBankingError, open_client
from finances.filters import Filters, place_after, read_filters
from finances.importers import ImportFileError, parse
from finances.money import money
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


def short_date(day: str) -> str:
    booked = date.fromisoformat(day)
    return f"{booked.day} {booked:%b}"


def full_date(day: str) -> str:
    return f"{short_date(day)} {day[:4]}"


def moment(when: datetime) -> str:
    """In this computer's time."""
    day = "today" if when.date() == date.today() else short_date(when.date().isoformat())
    return f"{day} at {when:%H:%M}"


def day_name(day: str) -> str:
    return f"{date.fromisoformat(day):%A} {short_date(day)}"


def month_name(day: str) -> str:
    return f"{date.fromisoformat(day):%B %Y}"


def asked_filters(month: str = "", category: str = "", show: str = "") -> FilterValues:
    return month, category, show


def sent_filters(
    month: OptionalText = "", category: OptionalText = "", show: OptionalText = ""
) -> FilterValues:
    """Every form of the dashboard also sends its filters, so they survive a change."""
    return month, category, show


Asked = Annotated[FilterValues, Depends(asked_filters)]
Sent = Annotated[FilterValues, Depends(sent_filters)]

# Said once, on the page after the change. The browser keeps only the key, for some seconds.
DONE = {
    "payment": "Category saved.",
    "merchant": "Category saved for this merchant.",
    "linked": "Linked. It now lowers that expense.",
    "unlinked": "Unlinked.",
    "confirmed": "Suggestions accepted.",
    "created": "Category added.",
    "updated": "Category saved.",
    "deleted": "Category deleted.",
    "started-again": "Started again. A copy of how it was is in the backups folder.",
    "connected": "Bank connected. Now update its payments.",
    "disconnected": "Bank disconnected.",
}

templates = Jinja2Templates(
    directory=HERE / "templates",
    context_processors=[lambda request: {"done": DONE.get(request.cookies.get("done", ""))}],
)
templates.env.filters["money"] = money
templates.env.filters["short_date"] = short_date
templates.env.filters["full_date"] = full_date
templates.env.filters["moment"] = moment
templates.env.filters["day_name"] = day_name
templates.env.filters["month_name"] = month_name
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
        if "done" in request.cookies and response.headers.get("content-type", "").startswith("text/html"):
            response.delete_cookie("done")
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
        connections = bank.connections(conn)
        return templates.TemplateResponse(request, "dashboard.html", {
            "filters": filters,
            "menu_month": month,
            "summary": summary,
            "reasons": reasons,
            "transactions": filters.apply(summary.transactions, reasons),
            "latest": _latest(conn, filters),
            "categories": categories.all_categories(conn),
            "new_count": inbox.count(conn),
            "bizum_count": len(inbox.bizums(conn)),
            "bank_problems": [c.problem for c in connections if c.problem],
            "without_balance": [c.bank for c in connections if not c.reads_balance and not c.expired],
            # What there is now says nothing about another month.
            "accounts": bank.balances(conn) if filters.month == date.today().replace(day=1) else [],
        })

    @app.get("/analytics")
    def show_analytics(request: Request, conn: Conn, month: str = ""):
        filters = _filters(conn, (month, "", ""))
        summary = month_summary(conn, f"{filters.month:%Y-%m}")
        by_name = {t.category.name: t.category for t in summary.transactions}
        return templates.TemplateResponse(request, "analytics.html", {
            "filters": filters,
            "menu_month": f"{filters.month:%Y-%m}",
            "summary": summary,
            "charts": [
                ("Expenses by category", summary.expenses, pie(summary.expenses_by_category)),
                ("Income by category", summary.income, pie(summary.income_by_category)),
            ],
            "links": {
                name: f"{filters.with_category(category).address}#transactions"
                for name, category in by_name.items()
            },
            "latest": _latest(conn, filters),
        })

    @app.get("/new")
    def show_new_payments(request: Request, conn: Conn):
        return templates.TemplateResponse(request, "new.html", {
            "transactions": inbox.new_payments(conn),
            "categories": categories.all_categories(conn),
            "uncategorized": UNCATEGORIZED,
        })

    @app.get("/bizums")
    def show_bizums(request: Request, conn: Conn):
        return templates.TemplateResponse(request, "bizums.html", {
            "transactions": inbox.bizums(conn),
            "categories": categories.all_categories(conn),
        })

    @app.post("/new/confirm")
    def confirm_new_payments(conn: Conn, up_to: Annotated[int, Form()]):
        inbox.confirm(conn, up_to)
        return _done("confirmed", "/new")

    @app.post("/assign")
    def assign_category(
        conn: Conn,
        transaction_id: Annotated[int, Form()],
        category_id: Annotated[int, Form()],
        applies_to: Annotated[Literal["payment", "merchant"], Form()],
        sent: Sent,
        back: OptionalText = "",
    ):
        came_from = _list(conn, sent, back)
        before = came_from.ids(conn)
        try:
            categories.assign(conn, transaction_id, category_id, applies_to == "merchant")
        except CategoryError as error:
            return PlainTextResponse(str(error), 400)
        return came_from.again(conn, before, transaction_id, applies_to)

    def expenses_page(
        request: Request, conn: sqlite3.Connection, refund_id: int, came_from: "ListShown",
        older: bool = False, error: str | None = None,
    ):
        """Where the user says which expense some money pays back."""
        try:
            refund = shared.refund(conn, refund_id)
        except shared.SharedError as problem:
            return PlainTextResponse(str(problem), 400)
        expenses, first_day = shared.expenses_near(conn, refund, older)
        likely = shared.likely(refund, expenses)
        others = [e for e in expenses if e not in likely]
        month = refund.booking_date[:7]
        query = urlencode(came_from.fields | {"older": "yes"})
        return templates.TemplateResponse(request, "pays_back.html", {
            "refund": refund,
            "likely": likely,
            "expenses": others,
            "left": {e.id: shared.left_for(e, refund_id) for e in expenses},
            "other_months": any(e.booking_date[:7] != month for e in expenses),
            "first_older": next((e.id for e in others if e.booking_date < first_day), None),
            "older_address": not older and shared.has_older(conn, first_day)
            and f"/pays-back/{refund_id}?{query}#older",
            "fields": came_from.fields,
            "back_address": f"{came_from.address}#t{refund_id}",
            "error": error,
        }, status_code=400 if error else 200)

    @app.get("/pays-back/{refund_id}")
    def choose_expense(
        request: Request, conn: Conn, refund_id: int, asked: Asked, back: str = "", older: str = ""
    ):
        return expenses_page(request, conn, refund_id, _list(conn, asked, back), older == "yes")

    @app.post("/pays-back/{refund_id}")
    def link_refund(
        request: Request, conn: Conn, refund_id: int, expense_id: Annotated[int, Form()],
        sent: Sent, back: OptionalText = "",
    ):
        came_from = _list(conn, sent, back)
        before = came_from.ids(conn)
        try:
            shared.link(conn, refund_id, expense_id)
        except shared.SharedError as error:
            return expenses_page(request, conn, refund_id, came_from, error=str(error))
        return came_from.again(conn, before, refund_id, "linked")

    @app.post("/pays-back/{refund_id}/undo")
    def unlink_refund(
        conn: Conn, refund_id: int, transaction_id: Annotated[int, Form()], sent: Sent, back: OptionalText = ""
    ):
        """`transaction_id` is the payment where the button was: the refund or its expense."""
        came_from = _list(conn, sent, back)
        before = came_from.ids(conn)
        shared.unlink(conn, refund_id)
        return came_from.again(conn, before, transaction_id, "unlinked")

    @app.get("/categories")
    def edit_categories(request: Request, conn: Conn, asked: Asked):
        return _edit_categories(request, conn, asked)

    @app.post("/categories")
    def create_category(
        request: Request, conn: Conn, sent: Sent, name: OptionalText = "", kind: OptionalText = "",
        back: OptionalText = "",
    ):
        try:
            categories.create(conn, name, kind)
        except CategoryError as error:
            return templates.TemplateResponse(request, "category_new.html", {
                "filters": _filters(conn, sent), "error": str(error), "name": name, "kind": kind,
                "stay": back == "categories",
            }, status_code=400)
        filters = _filters(conn, sent)
        return _done("created", filters.edit_categories if back == "categories" else filters.address)

    @app.post("/start-again")
    def start_again(request: Request, conn: Conn, sent: Sent):
        try:
            categories.start_again(conn, db_path)
        except CategoryError as error:
            return _edit_categories(request, conn, sent, str(error))
        return _done("started-again", _filters(conn, sent).address)

    @app.post("/categories/{category_id}")
    def update_category(
        request: Request, conn: Conn, category_id: int, sent: Sent,
        name: OptionalText = "", kind: OptionalText = "",
    ):
        try:
            categories.update(conn, category_id, name, kind)
        except CategoryError as error:
            return _edit_categories(request, conn, sent, str(error))
        return _done("updated", _filters(conn, sent).edit_categories)

    @app.post("/categories/{category_id}/delete")
    def delete_category(
        request: Request, conn: Conn, category_id: int, sent: Sent,
        move_to: Annotated[int, Form()],
    ):
        try:
            categories.delete(conn, category_id, move_to)
        except CategoryError as error:
            return _edit_categories(request, conn, sent, str(error))
        return _done("deleted", _filters(conn, sent).edit_categories)

    def bank_page(request: Request, conn: sqlite3.Connection, status: int = 200, **shown):
        try:
            open_bank_client().close()
            key_problem = None
        except EnableBankingError as error:
            key_problem = str(error)
        return templates.TemplateResponse(request, "bank.html", {
            "connections": bank.connections(conn), "balances": bank.balances(conn), "key_problem": key_problem,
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
        return _done("connected", "/bank")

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
        return _done("disconnected", "/bank")

    @app.post("/bank/forget")
    def forget_bank(conn: Conn, bank_name: Annotated[str, Form(alias="bank")]):
        bank.forget(conn, bank_name)
        return _done("disconnected", "/bank")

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


def _done(what: str, address: str) -> RedirectResponse:
    """Go to a page that says what was done."""
    response = RedirectResponse(address, 303)
    response.set_cookie("done", what, max_age=30, httponly=True, samesite="lax")
    return response


# The lists of any month, by their address.
WAITING = {"new": inbox.new_payments, "bizums": inbox.bizums}


@dataclass(frozen=True)
class ListShown:
    """The list a form is in, to go back to the same place: the dashboard's, the new payments or the Bizums."""

    filters: Filters | None  # None for the other two
    back: str = ""  # which of the other two, by its key in WAITING

    @property
    def fields(self) -> dict[str, str]:
        return self.filters.values if self.filters else {"back": self.back}

    @property
    def address(self) -> str:
        return self.filters.address if self.filters else f"/{self.back}"

    def ids(self, conn: sqlite3.Connection) -> list[int]:
        if self.filters is None:
            return [t.id for t in WAITING[self.back](conn)]
        month = f"{self.filters.month:%Y-%m}"
        transactions = month_summary(conn, month).transactions
        reasons = to_review(conn, month, transactions) if self.filters.review else {}
        return [t.id for t in self.filters.apply(transactions, reasons)]

    def again(self, conn: sqlite3.Connection, before: list[int], changed: int, done: str) -> RedirectResponse:
        """Go back to the list after a change in one of its payments."""
        place = place_after(before, set(self.ids(conn)), changed)
        nowhere = "#transactions" if self.filters else ""
        return _done(done, self.address + (f"#t{place}" if place else nowhere))


def _list(conn: sqlite3.Connection, values: FilterValues, back: str) -> ListShown:
    return ListShown(None, back) if back in WAITING else ListShown(_filters(conn, values))


def _filters(conn: sqlite3.Connection, values: FilterValues) -> Filters:
    return read_filters(*values, categories.all_categories(conn))


def _latest(conn: sqlite3.Connection, filters: Filters) -> Filters | None:
    """The latest month with data, seen in the same way."""
    day = conn.execute("SELECT max(booking_date) FROM transactions").fetchone()[0]
    return filters.in_month(day[:7]) if day else None


def _edit_categories(
    request: Request, conn: sqlite3.Connection, filter_values: FilterValues, error: str | None = None
):
    return templates.TemplateResponse(request, "categories.html", {
        "filters": _filters(conn, filter_values),
        "categories": categories.all_categories(conn),
        "kinds": KINDS,
        "uncategorized": UNCATEGORIZED,
        "choices": categories.choices(conn),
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
