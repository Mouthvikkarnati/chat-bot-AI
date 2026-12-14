"""Tests for the monitoring agent: audit events and stage timings."""

import json
import unittest

from case_study.monitoring import Monitor, average_processing_ms
from case_study.repository import Repository
from tests.support import make_db


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db(seed=False)
        self.repo = Repository(self.db.connection)
        self.monitor = Monitor(self.repo)
        with self.db.connection:
            self.repo.create_request("r1", "c1", "triage", "input", "approve", "ok")

    def tearDown(self):
        self.db.close()

    def test_stage_records_timing_when_block_fails(self):
        with self.assertRaises(RuntimeError):
            with self.monitor.stage("r1", "c1", "processing"):
                raise RuntimeError("boom")
        rows = self.repo.list_audit()
        self.assertEqual(rows[0]["event"], "timing")
        self.assertEqual(json.loads(rows[0]["detail"])["stage"], "processing")

    def test_average_processing_ms_ignores_other_stages(self):
        rows = [
            {"event": "timing", "detail": json.dumps({"stage": "processing", "ms": 10.0})},
            {"event": "timing", "detail": json.dumps({"stage": "processing", "ms": 20.0})},
            {"event": "timing", "detail": json.dumps({"stage": "other", "ms": 999.0})},
            {"event": "received", "detail": "text"},
        ]
        self.assertEqual(average_processing_ms(rows), 15.0)
        self.assertIsNone(average_processing_ms([]))
