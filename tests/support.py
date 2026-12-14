"""Shared helpers for hermetic tests: in-memory database and fixed clock."""

from datetime import date

from case_study.database import Database


def make_db(seed: bool = True) -> Database:
    db = Database(":memory:")
    db.initialize(seed=seed)
    return db


def fixed_today(value: date = date(2026, 2, 1)):
    return lambda: value
