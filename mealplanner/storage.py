"""Saved plans live in a SQLite file next to the code. The JSON column uses the
same format as export files, so import/export is just reading and writing it."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from . import config
from .models import MealPlan

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    budget_eur REAL NOT NULL,
    total_eur  REAL NOT NULL,
    plan_json  TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class SavedPlan:
    id: int
    name: str
    created_at: str
    budget_eur: float
    total_eur: float


class PlanStore:
    def __init__(self, db_path: Path | str = config.DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db, db:
            db.execute(SCHEMA)

    def _connect(self):
        return closing(sqlite3.connect(self.db_path))

    def save(self, plan: MealPlan) -> int:
        plan.created_at = plan.created_at or datetime.now().isoformat(timespec="seconds")
        plan.name = plan.name or default_name(plan)
        with self._connect() as db, db:
            cur = db.execute(
                "INSERT INTO plans (name, created_at, budget_eur, total_eur, plan_json) VALUES (?, ?, ?, ?, ?)",
                (plan.name, plan.created_at, plan.profile.budget_eur, plan.total_cost_eur, plan.model_dump_json()),
            )
            return cur.lastrowid

    def all(self) -> list[SavedPlan]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, name, created_at, budget_eur, total_eur FROM plans ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [SavedPlan(*row) for row in rows]

    def load(self, plan_id: int) -> MealPlan:
        with self._connect() as db:
            row = db.execute("SELECT plan_json FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            raise KeyError(plan_id)
        return MealPlan.model_validate_json(row[0])

    def rename(self, plan_id: int, name: str) -> None:
        plan = self.load(plan_id)
        plan.name = name
        with self._connect() as db, db:
            db.execute("UPDATE plans SET name = ?, plan_json = ? WHERE id = ?", (name, plan.model_dump_json(), plan_id))

    def delete(self, plan_id: int) -> None:
        with self._connect() as db, db:
            db.execute("DELETE FROM plans WHERE id = ?", (plan_id,))


def default_name(plan: MealPlan) -> str:
    p = plan.profile
    return f"{p.goal.label}, {p.diet.label.lower()}, €{p.budget_eur:.0f} ({plan.created_at[:10]})"


def export_json(plan: MealPlan) -> str:
    return plan.model_dump_json(indent=2)


def import_json(text: str | bytes) -> MealPlan:
    try:
        return MealPlan.model_validate_json(text)
    except ValidationError as e:
        raise ValueError(f"That doesn't look like a plan exported from this app ({e.error_count()} problems).") from e
