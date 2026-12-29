"""Reaching the app through Tailscale, from the owner's devices only."""

import json

import pytest
from fastapi.testclient import TestClient

from finances.private import PrivateAccess, PrivateAccessError, read_status
from finances.web import create_app

HOST, OWNER = "mac.tail1.ts.net", "me@example.com"
FROM_ME = {"host": HOST, "x-forwarded-for": "100.64.0.2", "tailscale-user-login": OWNER}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "a.db", private=PrivateAccess(HOST, OWNER)), base_url="http://localhost")


def test_this_computer_and_my_devices(client):
    assert client.get("/dashboard").status_code == 200
    assert client.get("/dashboard", headers=FROM_ME).status_code == 200
    saved = client.post(
        "/categories", data={"name": "X", "kind": "expense"}, headers=FROM_ME | {"origin": f"https://{HOST}"}
    )
    assert saved.status_code == 200


@pytest.mark.parametrize("changes", [
    {"tailscale-user-login": "other@example.com"},
    {"tailscale-user-login": ""},
    {"tailscale-funnel-request": "?1"},  # from the internet
    {"host": "localhost"},
    {"host": "evil.example"},
])
def test_anyone_else_is_refused(client, changes):
    assert client.get("/dashboard", headers=FROM_ME | changes).status_code == 403


def test_other_websites_are_refused(client):
    sent = client.post("/load-sample", headers=FROM_ME | {"origin": "https://evil.example"})
    assert sent.status_code == 403


def test_without_private_access_nothing_forwarded_is_accepted(tmp_path):
    client = TestClient(create_app(tmp_path / "a.db"), base_url="http://localhost")
    assert client.get("/", headers={"x-forwarded-for": "100.64.0.2"}).status_code == 400
    assert client.get("/", headers=FROM_ME).status_code == 400


def status(**changes):
    return json.dumps({
        "BackendState": "Running", "Self": {"DNSName": f"{HOST}.", "UserID": 7},
        "User": {"7": {"LoginName": OWNER}, "8": {"LoginName": "x"}},
    } | changes)


def test_reads_the_name_and_owner_from_tailscale():
    assert read_status(status()) == PrivateAccess(HOST, OWNER)


@pytest.mark.parametrize("text", [
    "", "[]", status(BackendState="Stopped"), status(Self={"DNSName": "", "UserID": 7}), status(User={}), status(Self=None),
])
def test_tailscale_that_is_not_ready(text):
    with pytest.raises(PrivateAccessError):
        read_status(text)
