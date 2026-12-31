"""Copies of the database, next to it: one a day, and one before a new version changes its tables
or the user starts again.

They undo a mistake or a damaged file. They do not help if the whole disk is lost.
"""

import os
import re
import sqlite3
from datetime import date
from pathlib import Path

KEEP = 14


def daily(path: str | Path) -> None:
    """Copy the database unless today's copy exists, and remove the oldest daily copies."""
    path = Path(path)
    copy = _folder(path) / f"{path.stem}-{date.today()}.db"
    if not path.exists() or copy.exists():
        return
    _copy(path, copy)
    mine = re.compile(re.escape(path.stem) + r"-\d{4}-\d\d-\d\d\.db")
    for old in sorted(p for p in copy.parent.iterdir() if mine.fullmatch(p.name))[:-KEEP]:
        old.unlink()


def before(path: Path, what: str) -> None:
    """Always make a new copy, which is never replaced or removed.

    Today's daily copy may be missing the latest choices.
    """
    name = f"{path.stem}-before-{what}-{date.today()}"
    copy, number = _folder(path) / f"{name}.db", 1
    while copy.exists():
        number += 1
        copy = copy.with_name(f"{name}-{number}.db")
    _copy(path, copy)


def _folder(path: Path) -> Path:
    return path.parent / "backups"


def _copy(path: Path, copy: Path) -> None:
    copy.parent.mkdir(mode=0o700, exist_ok=True)
    copy.parent.chmod(0o700)
    unfinished = copy.with_suffix(".part")
    unfinished.unlink(missing_ok=True)
    try:
        os.close(os.open(unfinished, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        source = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
        target = sqlite3.connect(unfinished)
        try:
            source.backup(target)  # safe while the app is using the database
        finally:
            target.close()
            source.close()
        os.replace(unfinished, copy)
    finally:
        unfinished.unlink(missing_ok=True)
