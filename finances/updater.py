"""Ask the banks for new payments every few hours while the app is open."""

import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

from finances import backup, bank, db
from finances.enable_banking import EnableBanking, EnableBankingError

log = logging.getLogger(__name__)


class Updater:
    """Looks often at the clock, and only asks when `bank.due` says so.

    The time of the last question is in the database, so closing the app or putting the
    computer to sleep neither loses a turn nor asks more than the bank allows.
    """

    def __init__(
        self, db_path: str | Path, open_client: Callable[[], EnableBanking], every_seconds: float = 60
    ):
        self._db_path = Path(db_path)
        self._open_client = open_client
        self._every_seconds = every_seconds
        self._one_at_a_time = threading.Lock()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, name="bank updates", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()

    def check(self) -> None:
        conn = db.connect(self._db_path)
        try:
            with self._one_at_a_time:
                accounts = bank.due(conn)
                if not accounts:
                    return
                try:
                    with self._open_client() as client:
                        bank.update(conn, client, accounts)
                except EnableBankingError as error:  # such as a missing key
                    bank.note_problem(conn, accounts, str(error))
        finally:
            conn.close()

    def update_now(self, conn: sqlite3.Connection) -> list[bank.AccountUpdate]:
        """When the user asks. It waits if an automatic update is running."""
        with self._one_at_a_time, self._open_client() as client:
            return bank.update(conn, client)

    def _run(self) -> None:
        while True:
            for job in (self.check, lambda: backup.daily(self._db_path)):
                try:
                    job()
                except Exception:  # whatever happens, try again later
                    log.exception("Ha fallado una tarea automática")
            if self.stopped.wait(self._every_seconds):
                return
