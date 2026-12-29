"""Reach the app from the owner's other devices through Tailscale.

`tailscale serve` receives the encrypted connection on this computer and passes the request
on. It says who sent it in headers that a visitor can't forge, because it removes any that
arrive from outside: https://tailscale.com/s/serve-headers
"""

import json
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass

COMMANDS = ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
FORWARDED = ("x-forwarded-for", "x-forwarded-host", "tailscale-user-login", "tailscale-funnel-request")


class PrivateAccessError(Exception):
    """Tailscale is not ready; the message is shown to the user."""


@dataclass(frozen=True)
class PrivateAccess:
    host: str  # this computer's name in Tailscale
    owner: str  # the account it belongs to

    def allows(self, headers: Mapping[str, str]) -> bool:
        return (
            headers.get("host") == self.host
            and headers.get("tailscale-user-login") == self.owner
            and "tailscale-funnel-request" not in headers  # from the public internet
        )


def is_forwarded(headers: Mapping[str, str]) -> bool:
    return any(name in headers for name in FORWARDED)


def find() -> PrivateAccess:
    command = next((found for name in COMMANDS if (found := shutil.which(name))), None)
    if command is None:
        raise PrivateAccessError("Tailscale is not installed on this computer.")
    try:
        answer = subprocess.run(
            [command, "status", "--json"], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        raise PrivateAccessError("Tailscale does not answer. Open it and try again.") from None
    return read_status(answer.stdout)


def read_status(text: str) -> PrivateAccess:
    try:
        status = json.loads(text)
        if status["BackendState"] != "Running":
            raise PrivateAccessError("Tailscale is not connected. Open it, sign in and try again.")
        host = status["Self"]["DNSName"].rstrip(".")
        owner = status["User"][str(status["Self"]["UserID"])]["LoginName"]
    except (ValueError, KeyError, TypeError, AttributeError):
        host = owner = ""
    if not host or not owner:
        raise PrivateAccessError("Tailscale does not say this computer's name and owner.")
    return PrivateAccess(host, owner)
