import sqlite3
from datetime import date

import pytest

from finances import backup, categories, db
from finances.summary import month_summary

# The database as the first version created it.
FIRST_VERSION = """
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY, account TEXT NOT NULL, account_name TEXT NOT NULL,
    booking_date TEXT NOT NULL, cents INTEGER NOT NULL CHECK (cents >= 0),
    direction TEXT NOT NULL CHECK (direction IN ('DBIT', 'CRDT')),
    description TEXT NOT NULL, reference TEXT
);
CREATE INDEX transactions_by_date ON transactions (booking_date);
CREATE TABLE corrections (merchant TEXT PRIMARY KEY, category TEXT NOT NULL);
INSERT INTO transactions VALUES (7, 'a', 'A', '2026-01-05', 100, 'DBIT', 'KIOSCO 1', 'r');
INSERT INTO corrections VALUES ('KIOSCO', 'Leisure');
"""


def test_first_version_data_and_corrections_are_kept(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(FIRST_VERSION)
    old.close()
    for _ in range(2):  # opening again must change nothing
        conn = db.connect(path)
        [row] = conn.execute("SELECT * FROM transactions").fetchall()
        assert (row["id"], row["cents"], row["category_id"]) == (7, 100, None)
        assert categories.Categorizer(conn).category_of("KIOSCO 1", None).name == "Leisure"
        conn.close()


def test_deleted_default_categories_do_not_come_back(tmp_path):
    path = tmp_path / "new.db"
    conn = db.connect(path)
    ids = {c.name: c.id for c in categories.all_categories(conn)}
    categories.delete(conn, ids["Cash"], move_to=ids["Fees"])
    conn.close()
    assert "Cash" not in [c.name for c in categories.all_categories(db.connect(path))]


def test_only_the_owner_can_read_the_file(tmp_path):
    path = tmp_path / "data" / "new.db"
    db.connect(path).close()
    assert path.stat().st_mode & 0o077 == 0 and path.parent.stat().st_mode & 0o077 == 0
    path.chmod(0o644)  # as earlier versions left it
    db.connect(path).close()
    assert path.stat().st_mode & 0o777 == 0o600


def test_third_version_choices_are_kept(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:3])
        old = db.connect(path)
    old.executescript("""
        INSERT INTO transactions VALUES (7, 'a', 'A', '2026-01-05', 100, 'DBIT', 'KIOSCO', 'r', 3);
        INSERT INTO merchant_categories VALUES ('TALLER', 5);
    """)
    old.close()
    conn = db.connect(path)
    [row] = conn.execute("SELECT * FROM transactions").fetchall()
    assert (row["id"], row["category_id"], row["payment_text"]) == (7, 3, "")
    known = categories.Categorizer(conn)
    assert known.category_of("TALLER", None).id == 5
    assert known.is_chosen("KIOSCO", 3) and known.is_chosen("TALLER", None)


@pytest.fixture
def previous(tmp_path, monkeypatch):
    """A database of the version before shared expenses, with data."""
    path = tmp_path / "data" / "old.db"
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:5])
        old = db.connect(path)
    old.executescript("""
        INSERT INTO transactions (id, account, account_name, booking_date, cents, direction, description,
                                  category_id, is_new) VALUES
            (7, 'a', 'A', '2026-01-05', 4000, 'DBIT', 'RESTAURANTE SOL', NULL, 0),
            (8, 'a', 'A', '2026-01-06', 2000, 'CRDT', 'BIZUM ANA', NULL, 1),
            (9, 'a', 'A', '2026-01-07', 1000, 'DBIT', 'KIOSCO', 3, 0),
            (10, 'a', 'A', '2026-01-08', 500, 'DBIT', 'TALLER', NULL, 0);
        INSERT INTO merchant_categories VALUES ('TALLER', 5, 0);
        INSERT INTO categories (name, kind) VALUES ('Mine', 'expense');
    """)
    old.close()
    return path


def copies(path):
    return sorted(p.name for p in (path.parent / "backups").iterdir())


def version(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def test_previous_version_is_kept_and_copied_before_migrating(previous):
    backup.daily(previous)
    old = sqlite3.connect(previous)
    old.execute("UPDATE transactions SET category_id = 4 WHERE id = 9")  # after today's copy
    old.commit()
    old.close()
    for _ in range(2):  # opening again makes no more copies
        conn = db.connect(previous)
        month = month_summary(conn, "2026-01")
        assert (month.income, month.expenses, month.balance) == (0, 5500, -5500)
        assert month.waiting_in == 2000  # the Bizum, until it is reviewed
        assert [(t.id, t.category.id) for t in month.transactions] == [(10, 5), (9, 4), (8, 16), (7, 2)]
        assert "Mine" in [c.name for c in categories.all_categories(conn)]
        assert [row[0] for row in conn.execute("SELECT id FROM transactions WHERE is_new = 1")] == [8]
        conn.close()
    assert version(previous) == len(db.MIGRATIONS)
    before = f"old-before-update-{date.today()}.db"
    assert copies(previous) == [f"old-{date.today()}.db", before]
    copy = previous.parent / "backups" / before
    assert version(copy) == 5 and copy.stat().st_mode & 0o077 == 0
    assert sqlite3.connect(copy).execute("SELECT category_id FROM transactions WHERE id = 9").fetchone() == (4,)


def test_a_copy_never_replaces_another(previous):
    folder = previous.parent / "backups"
    folder.mkdir()
    first = folder / f"old-before-update-{date.today()}.db"
    first.write_text("mine")
    db.connect(previous).close()
    assert first.read_text() == "mine"
    assert copies(previous) == [f"old-before-update-{date.today()}-2.db", first.name]
    backup.daily(previous)
    assert len(copies(previous)) == 3  # and the daily cleaning leaves them


def test_without_a_copy_nothing_is_migrated(previous):
    (previous.parent / "backups").write_text("a file, so there can be no folder")
    before = previous.read_bytes()
    with pytest.raises(db.NotMigratedError, match="was not changed.*backups"):
        db.connect(previous)
    assert previous.read_bytes() == before and version(previous) == 5


def test_a_new_database_needs_no_copy(tmp_path):
    db.connect(tmp_path / "new.db").close()
    assert [p.name for p in tmp_path.iterdir()] == ["new.db"]
