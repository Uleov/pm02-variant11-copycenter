import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_v1(db_path):
    conn = connect(db_path)
    try:
        with open(os.path.join(BASE_DIR, "schema_v1.sql"), "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.commit()
    finally:
        conn.close()


def migrate_to_v2(db_path):
    conn = connect(db_path)
    try:
        cols = [row["name"] for row in conn.execute("PRAGMA table_info(order_items)").fetchall()]
        if "reprinted_copies" not in cols:
            conn.execute(
                "ALTER TABLE order_items ADD COLUMN reprinted_copies INTEGER NOT NULL DEFAULT 0 CHECK(reprinted_copies >= 0)"
            )
        if "client_confirmed" not in cols:
            conn.execute(
                "ALTER TABLE order_items ADD COLUMN client_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(client_confirmed IN (0, 1))"
            )
        with open(os.path.join(BASE_DIR, "migrate_v2.sql"), "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.commit()
    finally:
        conn.close()


def get_schema_version(db_path):
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()
        return row["value"] if row else "1"
    finally:
        conn.close()
