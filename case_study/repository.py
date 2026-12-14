"""Repository: the only layer that writes SQL for application tables."""

import logging
import sqlite3

from .models import CompiledQuery

logger = logging.getLogger(__name__)


class Repository:
    """Thin data-access object. Services group writes with ``transaction()``."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def transaction(self) -> sqlite3.Connection:
        """Use as ``with repo.transaction():``; commits on success and rolls back on error."""
        return self.connection

    def add_order(self, order_id, customer, order_date, product, status, amount):
        with self.connection:
            self.connection.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
                                    (order_id, customer, order_date, product, status, amount))
        logger.info("Demo order added order_id=%s", order_id)

    def get_order(self, order_id: str, customer: str) -> dict | None:
        row = self.connection.execute(
            "SELECT * FROM orders WHERE order_id = ? AND customer_name = ? COLLATE NOCASE",
            (order_id, customer)).fetchone()
        return dict(row) if row else None

    def find_request_by_key(self, idempotency_key: str) -> dict | None:
        row = self.connection.execute(
            "SELECT * FROM requests WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        return dict(row) if row else None

    def create_request(self, request_id, correlation_id, category, input_text, decision, reason,
                       idempotency_key=None):
        self.connection.execute(
            "INSERT INTO requests (id, correlation_id, category, input, decision, reason, idempotency_key) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (request_id, correlation_id, category, input_text, decision, reason, idempotency_key))

    def add_action(self, request_id, kind):
        self.connection.execute("INSERT INTO actions (request_id, kind) VALUES (?, ?)", (request_id, kind))

    def add_notification(self, request_id, audience, message):
        self.connection.execute("INSERT INTO notifications (request_id, audience, message) VALUES (?, ?, ?)",
                                (request_id, audience, message))

    def add_audit(self, request_id, correlation_id, event, detail):
        self.connection.execute(
            "INSERT INTO audit (request_id, correlation_id, event, detail) VALUES (?, ?, ?, ?)",
            (request_id, correlation_id, event, detail))

    def run_query(self, query: CompiledQuery) -> list[dict]:
        """Execute a compiled, allowlisted SELECT with bound parameters."""
        return [dict(row) for row in self.connection.execute(query.sql, query.params).fetchall()]

    def list_requests(self):
        return self._list("SELECT * FROM requests ORDER BY rowid DESC")

    def list_actions(self):
        return self._list("SELECT * FROM actions ORDER BY id DESC")

    def list_notifications(self):
        return self._list("SELECT * FROM notifications ORDER BY id DESC")

    def list_audit(self):
        return self._list("SELECT * FROM audit ORDER BY id DESC")

    def _list(self, sql: str) -> list[dict]:
        return [dict(row) for row in self.connection.execute(sql).fetchall()]
