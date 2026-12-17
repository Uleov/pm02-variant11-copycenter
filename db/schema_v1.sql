PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('schema_version', '1');

CREATE TABLE IF NOT EXISTS papers (
    code TEXT PRIMARY KEY,
    format TEXT NOT NULL,
    gsm INTEGER NOT NULL CHECK(gsm > 0),
    initial_stock INTEGER NOT NULL CHECK(initial_stock >= 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    client_code TEXT NOT NULL,
    due_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft','returned','reserved','printed','checked','reprint_needed','issued','cancelled')),
    version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
    rule_version TEXT NOT NULL DEFAULT 'V1' CHECK(rule_version IN ('V1','V2')),
    total_cost INTEGER NOT NULL DEFAULT 0 CHECK(total_cost >= 0),
    return_reason TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders(id),
    paper_code TEXT NOT NULL REFERENCES papers(code),
    pages INTEGER NOT NULL CHECK(pages > 0),
    copies INTEGER NOT NULL CHECK(copies > 0),
    mode TEXT NOT NULL CHECK(mode IN ('single','duplex')),
    sheets INTEGER NOT NULL CHECK(sheets > 0),
    cost INTEGER NOT NULL CHECK(cost >= 0),
    printed_copies INTEGER NOT NULL DEFAULT 0 CHECK(printed_copies >= 0),
    good_copies INTEGER NOT NULL DEFAULT 0 CHECK(good_copies >= 0),
    defect_copies INTEGER NOT NULL DEFAULT 0 CHECK(defect_copies >= 0),
    issued_copies INTEGER NOT NULL DEFAULT 0 CHECK(issued_copies >= 0)
);

CREATE TABLE IF NOT EXISTS reserves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES order_items(id),
    paper_code TEXT NOT NULL REFERENCES papers(code),
    sheets INTEGER NOT NULL CHECK(sheets > 0),
    state TEXT NOT NULL CHECK(state IN ('active','consumed','released'))
);

CREATE TABLE IF NOT EXISTS consumptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES order_items(id),
    paper_code TEXT NOT NULL REFERENCES papers(code),
    sheets INTEGER NOT NULL CHECK(sheets > 0),
    moment TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(reason IN ('print','reprint'))
);

CREATE TABLE IF NOT EXISTS defect_acts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES order_items(id),
    copies INTEGER NOT NULL CHECK(copies > 0),
    reason TEXT NOT NULL,
    decision TEXT NOT NULL,
    author TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders(id),
    version INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    author TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(order_id, version)
);

CREATE TABLE IF NOT EXISTS events (
    event_no INTEGER PRIMARY KEY AUTOINCREMENT,
    moment TEXT NOT NULL,
    profile TEXT NOT NULL,
    object_id TEXT NOT NULL,
    action TEXT NOT NULL,
    old_state TEXT NOT NULL,
    new_state TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    base_ref TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS commands (
    command_id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response_json TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
