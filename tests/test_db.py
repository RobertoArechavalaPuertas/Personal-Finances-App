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
