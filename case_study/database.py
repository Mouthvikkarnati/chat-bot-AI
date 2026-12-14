"""SQLite connection, schema creation, and additive migrations for existing databases."""

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    name TEXT PRIMARY KEY COLLATE NOCASE, email TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    name TEXT PRIMARY KEY COLLATE NOCASE, stock INTEGER NOT NULL CHECK(stock >= 0)
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY, customer_name TEXT NOT NULL,
    order_date TEXT NOT NULL, product_name TEXT NOT NULL,
    status TEXT NOT NULL, amount REAL NOT NULL CHECK(amount >= 0)
);
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, correlation_id TEXT, category TEXT NOT NULL, input TEXT NOT NULL,
    decision TEXT NOT NULL, reason TEXT NOT NULL, idempotency_key TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
    kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
    audience TEXT NOT NULL, message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
    correlation_id TEXT, event TEXT NOT NULL, detail TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""

# Columns added after the first release; older database files are upgraded in place.
ADDED_COLUMNS = {
    "requests": {"correlation_id": "TEXT", "idempotency_key": "TEXT"},
    "audit": {"correlation_id": "TEXT"},
}
IDEMPOTENCY_INDEX = (
    "CREATE UNIQUE INDEX IF NOT EXISTS requests_idempotency_key "
    "ON requests(idempotency_key) WHERE idempotency_key IS NOT NULL"
)


class Database:
    """Own a SQLite connection. Callers group related writes in a transaction."""

    def __init__(self, path: str | Path):
        self.connection = sqlite3.connect(str(path), timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")

    def close(self):
        self.connection.close()

    def initialize(self, seed: bool = True):
        """Create or upgrade tables and optionally insert demo records without overwriting data."""
        self.connection.executescript(SCHEMA)
        with self.connection:
            for table, columns in ADDED_COLUMNS.items():
                existing = {row["name"] for row in self.connection.execute(f"PRAGMA table_info({table})")}
                for column, declaration in columns.items():
                    if column not in existing:
                        self.connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
                        logger.info("Migrated table=%s added column=%s", table, column)
            self.connection.execute(IDEMPOTENCY_INDEX)
        if seed:
            with self.connection:
                self.connection.executemany("INSERT OR IGNORE INTO customers VALUES (?, ?)", [
                    ("John Doe", "john@example.com"), ("Jane Doe", "jane@example.com")])
                self.connection.executemany("INSERT OR IGNORE INTO products VALUES (?, ?)", [
                    ("Wireless Mouse", 12), ("Keyboard", 0)])
                self.connection.executemany("INSERT OR IGNORE INTO orders VALUES (?, ?, ?, ?, ?, ?)", [
                    ("ORD-1001", "John Doe", "2026-01-10", "Wireless Mouse", "delivered", 29.99),
                    ("ORD-1002", "John Doe", "2026-01-01", "Keyboard", "delivered", 49.99),
                    ("ORD-1003", "Jane Doe", "2026-02-05", "Keyboard", "shipped", 49.99)])
        logger.info("Database initialized seed=%s", seed)
