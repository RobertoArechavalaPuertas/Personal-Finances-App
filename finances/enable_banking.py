"""Talk to the Enable Banking API. Only the read-only account calls exist here.

Reference: https://enablebanking.com/docs/api/reference/
"""

import os
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import httpx2
import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from finances.importers import account_name

API = "https://api.enablebanking.com"
COUNTRY = "ES"
MAX_PAGES = 1000

SESSION_ENDED = {
    "CLOSED_SESSION", "EXPIRED_SESSION", "REVOKED_SESSION", "SESSION_DOES_NOT_EXIST",
    "WRONG_SESSION_STATUS",
}
PERIOD_NOT_AVAILABLE = "WRONG_TRANSACTIONS_PERIOD"
EXPLANATIONS = {
    "ASPSP_RATE_LIMIT_EXCEEDED": "Se ha agotado el límite diario de actualizaciones del banco. Vuelve a intentarlo mañana.",
    "ASPSP_TIMEOUT": "El banco ha tardado demasiado en responder. Vuelve a intentarlo más tarde.",
    "ASPSP_ERROR": "El banco ha tenido un problema. Vuelve a intentarlo dentro de una hora.",
    "ASPSP_PSU_ACTION_REQUIRED": "El banco necesita que antes hagas algo en su app o en su web.",
    "REDIRECT_URI_NOT_ALLOWED": "La dirección de vuelta no está registrada en tu aplicación de Enable Banking.",
    **dict.fromkeys(SESSION_ENDED, "El acceso al banco ha caducado. Vuelve a conectarlo."),
}


class EnableBankingError(Exception):
    """Something went wrong; the message is shown to the user."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Bank:
    name: str
    max_access_seconds: int


@dataclass(frozen=True)
class BankAccount:
    account: str  # the same across sessions
    uid: str  # only valid in one session
    name: str


@dataclass(frozen=True)
class Session:
    id: str
    accounts: list[BankAccount]


def find_key() -> Path:
    """The private key: FINANCES_KEY, or the only .pem file in ~/.finances."""
    if path := os.environ.get("FINANCES_KEY"):
        return Path(path).expanduser()
    folder = Path.home() / ".finances"
    keys = sorted(folder.glob("*.pem"))
    if not keys:
        raise EnableBankingError(f"No hay ninguna clave en {folder}.")
    if len(keys) > 1:
        raise EnableBankingError(
            f"Hay más de una clave en {folder}. Deja solo una o indica cuál en FINANCES_KEY."
        )
    return keys[0]


class EnableBanking:
    """Use it in a `with` block so its network connections are closed."""

    def __init__(self, key_file: Path, transport: httpx2.BaseTransport | None = None):
        # Enable Banking names the file it gives you after the application's id.
        self._app_id = key_file.stem
        if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", self._app_id):
            raise EnableBankingError(
                f"Cambia el nombre de {key_file.name} por el identificador de la aplicación seguido de .pem,"
                " como se llamaba al descargarlo."
            )
        try:
            self._key = load_pem_private_key(key_file.read_bytes(), password=None)
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
            self._key = None
        if not isinstance(self._key, RSAPrivateKey):
            raise EnableBankingError(f"{key_file} no se puede leer o no es una clave privada RSA.")
        self._http = httpx2.Client(base_url=API, timeout=90, transport=transport)

    def __enter__(self) -> "EnableBanking":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def application(self) -> tuple[str, list[str]]:
        """Return the environment (SANDBOX or PRODUCTION) and the registered return addresses."""
        data = self._call("GET", "/application")
        return _get(data, "environment", str), _get(data, "redirect_urls", list)

    def banks(self) -> list[Bank]:
        data = self._call("GET", "/aspsps", params={
            "country": COUNTRY, "psu_type": "personal", "service": "AIS",
        })
        return [
            Bank(_get(item, "name", str), _get(item, "maximum_consent_validity", int))
            for item in _get(data, "aspsps", list)
        ]

    def start(self, bank: str, return_address: str, state: str, valid_until: datetime) -> str:
        """Return the web address where the user gives permission."""
        data = self._call("POST", "/auth", json={
            "access": {
                "transactions": True, "balances": True, "valid_until": valid_until.isoformat(),
            },
            "aspsp": {"name": bank, "country": COUNTRY},
            "psu_type": "personal",
            "redirect_url": return_address,
            "state": state,
        })
        address = _get(data, "url", str)
        if not address.startswith("https://"):
            raise EnableBankingError("Enable Banking ha enviado una dirección que no es segura.")
        return address

    def open_session(self, code: str) -> Session:
        data = self._call("POST", "/sessions", json={"code": code})
        accounts = [
            BankAccount(_get(item, "identification_hash", str), item["uid"], account_name(item))
            for item in _get(data, "accounts", list)
            if isinstance(item, dict) and item.get("uid")  # none when the account is closed or blocked
        ]
        return Session(_get(data, "session_id", str), accounts)

    def close_session(self, session_id: str) -> None:
        self._call("DELETE", f"/sessions/{quote(session_id, safe='')}")

    def transactions(self, uid: str, since: date | None, longest: bool = False) -> list[dict]:
        """Every transaction since a day. With `longest`, as far back as the bank gives."""
        # No Psu-* headers: they need the user's public address, which the app doesn't know.
        # Without them, many banks allow four updates a day.
        params = {"date_from": since.isoformat()} if since else {}
        if longest:
            params["strategy"] = "longest"
        found = []
        for _ in range(MAX_PAGES):
            data = self._call("GET", f"/accounts/{quote(uid, safe='')}/transactions", params=params)
            found += _get(data, "transactions", list)
            next_page = data.get("continuation_key")
            if not next_page:
                return found
            if next_page == params.get("continuation_key"):
                break
            params = params | {"continuation_key": next_page}
        raise EnableBankingError("El banco no dejaba de enviar páginas.")

    def balances(self, uid: str) -> list[dict]:
        return _get(self._call("GET", f"/accounts/{quote(uid, safe='')}/balances"), "balances", list)

    def _call(self, method: str, path: str, **options) -> dict:
        try:
            response = self._http.request(
                method, path, headers={"Authorization": f"Bearer {self._token()}"}, **options
            )
        except httpx2.TimeoutException:
            raise EnableBankingError("Enable Banking ha tardado demasiado en responder. Vuelve a intentarlo más tarde.") from None
        except httpx2.HTTPError:
            raise EnableBankingError("No se puede conectar con Enable Banking. Comprueba tu conexión a internet.") from None
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise EnableBankingError(
                f"Enable Banking ha enviado una respuesta que la app no entiende ({response.status_code})."
            )
        if response.is_success:
            return data
        code = data.get("error") if isinstance(data.get("error"), str) else None
        if code in EXPLANATIONS:
            message = EXPLANATIONS[code]
        elif response.status_code == 401:
            message = (
                "Enable Banking ha rechazado la clave."
                " Comprueba que la aplicación está activa y que la clave es la suya."
            )
        else:
            message = f"Enable Banking ha respondido con un error ({response.status_code}{f' {code}' if code else ''})."
        raise EnableBankingError(message, code)

    def _token(self) -> str:
        now = int(time.time())
        claims = {
            "iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 300,
        }
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self._app_id})


def open_client() -> EnableBanking:
    return EnableBanking(find_key())


def _get(data: dict, name: str, kind: type):
    value = data.get(name) if isinstance(data, dict) else None
    if not isinstance(value, kind):
        raise EnableBankingError(f"A la respuesta de Enable Banking le falta un '{name}' válido.")
    return value
