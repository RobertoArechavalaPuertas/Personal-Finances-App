import sqlite3
from datetime import date, timedelta

from finances import backup, db


def test_one_copy_a_day_that_can_be_opened(tmp_path):
    path = tmp_path / "my data" / "finances.db"
    conn = db.connect(path)
    conn.execute("INSERT INTO categories (name, kind) VALUES ('Mine', 'expense')")
    conn.commit()
    backup.daily(path)
    [copy] = (path.parent / "backups").iterdir()
    assert copy.name == f"finances-{date.today()}.db"
    assert copy.stat().st_mode & 0o077 == 0 and copy.parent.stat().st_mode & 0o077 == 0
    assert sqlite3.connect(copy).execute("SELECT count(*) FROM categories WHERE name = 'Mine'").fetchone() == (1,)
    before = copy.read_bytes()
    conn.execute("DELETE FROM categories WHERE name = 'Mine'")
    conn.commit()
    backup.daily(path)
    assert copy.read_bytes() == before


def test_keeps_the_latest_copies_of_this_database_only(tmp_path):
    path = tmp_path / "finances.db"
    db.connect(path).close()
    folder = tmp_path / "backups"
    folder.mkdir()
    for days in range(1, 20):
        (folder / f"finances-{date.today() - timedelta(days=days)}.db").touch()
    (folder / "finances-mine.db").touch()
    (folder / "bank-2020-01-01.db").touch()
    backup.daily(path)
    names = {p.name for p in folder.iterdir()}
    assert len(names) == backup.KEEP + 2 and {"finances-mine.db", "bank-2020-01-01.db"} < names
    assert f"finances-{date.today()}.db" in names


def test_nothing_to_copy_yet(tmp_path):
    backup.daily(tmp_path / "none.db")
    assert list(tmp_path.iterdir()) == []
