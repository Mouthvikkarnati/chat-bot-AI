"""Tests for schema creation, migration, repository writes, rollback, and allowlisted queries."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from case_study.database import Database
from case_study.models import CompiledQuery
from case_study.repository import Repository
from case_study.services.sql_compiler import ORDER_SQL
from tests.support import make_db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.repo_conn = self.db.connection

    def tearDown(self):
        self.db.close()

    def test_seed_data_is_available(self):
        count = self.repo_conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        self.assertEqual(count, 3)

    def test_initialize_twice_does_not_duplicate_seed_rows(self):
        self.db.initialize()
        count = self.repo_conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        self.assertEqual(count, 3)

    def test_duplicate_idempotency_key_is_rejected_by_unique_index(self):
        self.repo_conn.execute(
            "INSERT INTO requests (id, category, input, decision, reason, idempotency_key) "
            "VALUES ('r1', 'triage', 'x', 'approve', 'ok', 'k1')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo_conn.execute(
                "INSERT INTO requests (id, category, input, decision, reason, idempotency_key) "
                "VALUES ('r2', 'triage', 'x', 'approve', 'ok', 'k1')")

    def test_failed_transaction_rolls_back_all_rows(self):
        with self.assertRaises(RuntimeError):
            with self.repo_conn:
                self.repo_conn.execute(
                    "INSERT INTO requests (id, category, input, decision, reason) "
                    "VALUES ('r1', 'triage', 'x', 'approve', 'ok')")
                raise RuntimeError("simulated failure")
        count = self.repo_conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        self.assertEqual(count, 0)

    def test_run_query_treats_injection_text_as_data(self):
        query = CompiledQuery(ORDER_SQL, ("x' OR '1'='1", "2026-01-01", "2026-01-31"))
        self.assertEqual(Repository(self.repo_conn).run_query(query), [])


class MigrationTests(unittest.TestCase):
    def test_old_schema_is_upgraded_in_place(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript(
                "CREATE TABLE requests (id TEXT PRIMARY KEY, category TEXT NOT NULL, input TEXT NOT NULL, "
                "decision TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT);"
                "CREATE TABLE audit (id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, event TEXT NOT NULL, "
                "detail TEXT NOT NULL, created_at TEXT);")
            conn.close()
            db = Database(path)
            db.initialize()
            columns = {row["name"] for row in db.connection.execute("PRAGMA table_info(requests)")}
            self.assertIn("idempotency_key", columns)
            self.assertIn("correlation_id", columns)
            db.close()
