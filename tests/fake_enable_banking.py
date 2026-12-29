"""A stand-in for api.enablebanking.com, following its API reference."""

import json

import httpx2
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from finances.enable_banking import EnableBanking

APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CALLBACK = "http://localhost:8000/bank/callback"
BANK = "Mock ASPSP"
REAL_BANK = "Kutxabank"

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = _key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
)


def payment(day, amount="10.00", reference=None, **changes):
    return {
        "entry_reference": reference or f"ref-{day}-{amount}",
        "transaction_amount": {"currency": "EUR", "amount": amount},
        "credit_debit_indicator": "DBIT",
        "status": "BOOK",
        "booking_date": day,
        "creditor": {"name": "KIOSCO"},
        "remittance_information": [],
    } | changes


def balance(amount, kind, **changes):
    return {
        "name": "Balance", "balance_amount": {"currency": "EUR", "amount": amount}, "balance_type": kind,
    } | changes


class FakeEnableBanking:
    page_size = 10

    def __init__(self, folder):
        self.key_file = folder / f"{APP_ID}.pem"
        self.key_file.write_bytes(PEM)
        self.environment = "SANDBOX"
        self.redirect_urls = [CALLBACK]
        self.max_validity = 180 * 86400
        self.payments = {"uid-1": [], "uid-2": []}
        self.balances = {"uid-1": [], "uid-2": []}
        self.errors = {}  # path -> (status, error code)
        self.requests = []
        self.started = None
        self.sessions = 0
        self.oldest_day = None  # the first day the bank still gives

    def client(self):
        return EnableBanking(self.key_file, httpx2.MockTransport(self.answer))

    def answer(self, request):
        assert request.url.host == "api.enablebanking.com" and request.url.scheme == "https"
        token = request.headers["authorization"].removeprefix("Bearer ")
        assert jwt.get_unverified_header(token) == {"typ": "JWT", "alg": "RS256", "kid": APP_ID}
        claims = jwt.decode(token, _key.public_key(), ["RS256"], audience="api.enablebanking.com")
        assert claims["iss"] == "enablebanking.com" and claims["exp"] - claims["iat"] <= 86400

        path = request.url.path
        self.requests.append((request.method, path, dict(request.url.params)))
        if path in self.errors:
            status, code = self.errors[path]
            return httpx2.Response(status, json={"message": "Oops", "code": status, "error": code})
        params = request.url.params
        if self.oldest_day and params.get("strategy") != "longest" and params.get("date_from", "9") < str(self.oldest_day):
            return httpx2.Response(422, json={"message": "Oops", "code": 422, "error": "WRONG_TRANSACTIONS_PERIOD"})
        return httpx2.Response(200, json=self.data(request, path))

    def data(self, request, path):
        if path == "/application":
            return {"environment": self.environment, "redirect_urls": self.redirect_urls, "active": True}
        if path == "/aspsps":
            assert dict(request.url.params) == {"country": "ES", "psu_type": "personal", "service": "AIS"}
            names = [BANK] if self.environment == "SANDBOX" else ["Bankinter", REAL_BANK]
            return {"aspsps": [
                {"name": name, "country": "ES", "maximum_consent_validity": self.max_validity} for name in names
            ]}
        if path == "/auth":
            self.started = json.loads(request.content)
            return {"url": "https://auth.enablebanking.com/start", "authorization_id": "x"}
        if path == "/sessions":
            assert json.loads(request.content) == {"code": "good-code"}
            self.sessions += 1
            return {"session_id": f"session-{self.sessions}", "accounts": [
                {"uid": "uid-1", "identification_hash": "hash-1", "name": "Secret Person", "details": "Nómina"},
                {"uid": "uid-2", "identification_hash": "hash-2", "name": "Secret Person", "product": "Ahorro"},
                {"uid": None, "identification_hash": "hash-3", "details": "Closed"},
            ]}
        if path.startswith("/sessions/"):
            assert request.method == "DELETE"
            return {"message": "OK"}
        if path.endswith("/balances"):
            assert self.started["access"]["balances"]
            return {"balances": self.balances.get(path.split("/")[2], [])}
        payments = self.payments[path.split("/")[2]]
        since = max(request.url.params.get("date_from", ""), str(self.oldest_day or ""))
        payments = [p for p in payments if (p["booking_date"] or "9999") >= since]
        start = int(request.url.params.get("continuation_key", 0))
        end = start + self.page_size
        return {
            "transactions": payments[start:end],
            "continuation_key": str(end) if end < len(payments) else None,
        }
