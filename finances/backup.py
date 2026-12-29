"""One copy of the database a day, next to it.

It undoes a mistake or a damaged file. It does not help if the whole disk is lost.
"""

import os
import re
import sqlite3
from datetime import date
from pathlib import Path

KEEP = 14


def daily(path: str | Path) -> None:
    """Copy the database unless today's copy exists, and remove the oldest ones."""
    path = Path(path)
    folder = path.parent / "backups"
    copy = folder / f"{path.stem}-{date.today()}.db"
    if not path.exists() or copy.exists():
        return
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    unfinished = copy.with_suffix(".part")
    unfinished.unlink(missing_ok=True)
    os.close(os.open(unfinished, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    source = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
    target = sqlite3.connect(unfinished)
    try:
        source.backup(target)  # safe while the app is using the database
    finally:
        target.close()
        source.close()
    os.replace(unfinished, copy)
    mine = re.compile(re.escape(path.stem) + r"-\d{4}-\d\d-\d\d\.db")
    for old in sorted(p for p in folder.iterdir() if mine.fullmatch(p.name))[:-KEEP]:
        old.unlink()
