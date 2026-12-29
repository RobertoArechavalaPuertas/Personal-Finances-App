import sqlite3

from finances import categories, db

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
