PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS reprint_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders(id),
    item_id INTEGER NOT NULL REFERENCES order_items(id),
    defect_act_id INTEGER NOT NULL REFERENCES defect_acts(id),
    copies INTEGER NOT NULL CHECK(copies > 0),
    mode TEXT NOT NULL CHECK(mode IN ('single','duplex')),
    status TEXT NOT NULL CHECK(status IN ('requested','done')),
    created_at TEXT NOT NULL,
    author TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS replenishments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_code TEXT NOT NULL REFERENCES papers(code),
    requested_sheets INTEGER NOT NULL CHECK(requested_sheets >= 0),
    delivered_sheets INTEGER NOT NULL DEFAULT 0 CHECK(delivered_sheets >= 0),
    status TEXT NOT NULL CHECK(status IN ('open','delivered')),
    created_at TEXT NOT NULL,
    author TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    author TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    skipped INTEGER NOT NULL,
    error_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_snapshots (
    code TEXT PRIMARY KEY,
    version INTEGER NOT NULL DEFAULT 1,
    filter_json TEXT NOT NULL,
    rows_json TEXT NOT NULL,
    author TEXT NOT NULL,
    created_at TEXT NOT NULL
);

UPDATE schema_meta SET value = '2' WHERE key = 'schema_version';
