from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterable

from .rule_engine import decide_next_action

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "queue.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _dict_factory(cursor: sqlite3.Cursor, row: tuple) -> dict:
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


@contextmanager
def get_conn() -> Iterable[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = _dict_factory
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_conn() as conn:
        conn.executescript(schema_sql)


def _normalize_stage(raw_stage: str | None) -> str:
    allowed = {"lead", "qualified", "proposal", "negotiation", "closed_won", "closed_lost"}
    value = (raw_stage or "lead").strip().lower()
    return value if value in allowed else "lead"


def _normalize_priority(raw_priority: int | None) -> int:
    return max(1, min(raw_priority or 3, 5))


def _upsert_business_conn(
    conn: sqlite3.Connection,
    *,
    name: str,
    owner_name: str | None,
    phone: str | None,
    email: str | None,
    stage: str | None,
    priority: int | None,
    notes: str | None,
) -> int:
    existing = conn.execute("SELECT id FROM businesses WHERE name = ?", (name,)).fetchone()
    normalized_stage = _normalize_stage(stage)
    normalized_priority = _normalize_priority(priority)

    if existing:
        conn.execute(
            """
            UPDATE businesses
            SET owner_name = COALESCE(?, owner_name),
                phone = COALESCE(?, phone),
                email = COALESCE(?, email),
                stage = ?,
                priority = ?,
                notes = COALESCE(?, notes),
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (owner_name, phone, email, normalized_stage, normalized_priority, notes, existing["id"]),
        )
        return int(existing["id"])

    row = conn.execute(
        """
        INSERT INTO businesses(name, owner_name, phone, email, stage, priority, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        (name, owner_name, phone, email, normalized_stage, normalized_priority, notes),
    ).fetchone()
    return int(row["id"])


def _ensure_open_action_conn(
    conn: sqlite3.Connection,
    *,
    business_id: int,
    action_type: str,
    due_date: date,
    source: str,
    notes: str | None,
) -> int:
    open_action = conn.execute(
        """
        SELECT id FROM actions
        WHERE business_id = ? AND status = 'open'
        ORDER BY due_date ASC, id ASC
        LIMIT 1
        """,
        (business_id,),
    ).fetchone()

    if open_action:
        conn.execute(
            """
            UPDATE actions
            SET status = 'cancelled',
                completed_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (open_action["id"],),
        )

    created = conn.execute(
        """
        INSERT INTO actions(business_id, action_type, due_date, source, notes)
        VALUES (?, ?, ?, ?, ?)
        RETURNING id
        """,
        (business_id, action_type, due_date.isoformat(), source, notes),
    ).fetchone()

    return int(created["id"])


def upsert_business(*, name: str, owner_name: str | None, phone: str | None, email: str | None, stage: str | None, priority: int | None, notes: str | None) -> int:
    with get_conn() as conn:
        return _upsert_business_conn(
            conn,
            name=name,
            owner_name=owner_name,
            phone=phone,
            email=email,
            stage=stage,
            priority=priority,
            notes=notes,
        )


def ensure_open_action(*, business_id: int, action_type: str, due_date: date, source: str, notes: str | None) -> int:
    with get_conn() as conn:
        return _ensure_open_action_conn(
            conn,
            business_id=business_id,
            action_type=action_type,
            due_date=due_date,
            source=source,
            notes=notes,
        )


def import_csv(file_name: str, content: bytes) -> dict:
    decoded = content.decode("utf-8-sig")
    reader = csv.DictReader(decoded.splitlines())
    required = {"name"}
    if not required.issubset(set(reader.fieldnames or [])):
        raise ValueError("CSV must include at least the 'name' column")

    inserted = 0
    with get_conn() as conn:
        batch = conn.execute(
            "INSERT INTO import_batches(filename, row_count) VALUES (?, 0) RETURNING id",
            (file_name,),
        ).fetchone()
        batch_id = int(batch["id"])

        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue

            raw_priority = (row.get("priority") or "3").strip() or "3"
            try:
                priority = int(raw_priority)
            except ValueError:
                priority = 3

            business_id = _upsert_business_conn(
                conn,
                name=name,
                owner_name=(row.get("owner_name") or "").strip() or None,
                phone=(row.get("phone") or "").strip() or None,
                email=(row.get("email") or "").strip() or None,
                stage=(row.get("stage") or "").strip() or None,
                priority=priority,
                notes=(row.get("notes") or "").strip() or None,
            )

            decision = decide_next_action(stage=(row.get("stage") or "lead"), touch_type="import", outcome=None)
            _ensure_open_action_conn(
                conn,
                business_id=business_id,
                action_type=decision.action_type,
                due_date=decision.due_date,
                source="import",
                notes=decision.notes,
            )
            inserted += 1

        conn.execute("UPDATE import_batches SET row_count = ? WHERE id = ?", (inserted, batch_id))

    return {"batch_id": batch_id, "processed_rows": inserted}


def get_today_queue() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                a.id AS action_id,
                a.action_type,
                a.due_date,
                a.notes AS action_notes,
                b.id AS business_id,
                b.name,
                b.owner_name,
                b.phone,
                b.email,
                b.stage,
                b.priority,
                b.last_touch_at
            FROM actions a
            JOIN businesses b ON b.id = a.business_id
            WHERE a.status = 'open' AND a.due_date <= date('now')
            ORDER BY b.priority ASC, a.due_date ASC, a.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def log_touch(*, action_id: int, touch_type: str, outcome: str | None, notes: str | None, created_by: str | None = None) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.id AS action_id, a.business_id, b.stage
            FROM actions a
            JOIN businesses b ON b.id = a.business_id
            WHERE a.id = ? AND a.status = 'open'
            """,
            (action_id,),
        ).fetchone()

        if not row:
            raise ValueError("Action not found or not open")

        conn.execute(
            """
            INSERT INTO touches(business_id, touch_type, outcome, notes, created_by)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["business_id"], touch_type, outcome, notes, created_by),
        )

        conn.execute(
            """
            UPDATE actions
            SET status = 'done',
                completed_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (action_id,),
        )

        conn.execute(
            """
            UPDATE businesses
            SET last_touch_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP,
                stage = CASE
                    WHEN ? IN ('won', 'closed_won') THEN 'closed_won'
                    WHEN ? IN ('lost', 'closed_lost', 'do_not_contact') THEN 'closed_lost'
                    ELSE stage
                END
            WHERE id = ?
            """,
            ((outcome or "").lower(), (outcome or "").lower(), row["business_id"]),
        )

        current_stage_row = conn.execute("SELECT stage FROM businesses WHERE id = ?", (row["business_id"],)).fetchone()
        decision = decide_next_action(
            stage=current_stage_row["stage"],
            touch_type=touch_type,
            outcome=outcome,
        )

        next_action_id = conn.execute(
            """
            INSERT INTO actions(business_id, action_type, due_date, source, notes)
            VALUES (?, ?, ?, 'rule_engine', ?)
            RETURNING id
            """,
            (row["business_id"], decision.action_type, decision.due_date.isoformat(), decision.notes),
        ).fetchone()["id"]

        return {
            "business_id": row["business_id"],
            "completed_action_id": action_id,
            "next_action_id": next_action_id,
            "next_due_date": decision.due_date.isoformat(),
            "next_action_type": decision.action_type,
        }
