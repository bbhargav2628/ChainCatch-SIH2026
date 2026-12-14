"""
Lightweight SQLite persistence for generated analyses.

Replaces the ephemeral in-memory dict so `/api/report/{case_id}` continues to
work across server restarts or Render free-tier cold sleeps.
"""

import json
import sqlite3
import time
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).resolve().parent.parent / "cache" / "analyses.db"
MAX_STORED_CASES = 500


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analyses (
            case_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """
    )
    return conn


def save_analysis(case_id: str, analysis: dict) -> None:
    """Persist a finalized analysis dict by case_id and prune old rows."""
    now = time.time()
    payload = json.dumps(analysis)
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO analyses (case_id, payload, created_at) VALUES (?, ?, ?)",
            (case_id, payload, now),
        )
        conn.execute(
            """
            DELETE FROM analyses
            WHERE case_id NOT IN (
                SELECT case_id FROM analyses ORDER BY created_at DESC LIMIT ?
            )
            """,
            (MAX_STORED_CASES,),
        )


def get_analysis(case_id: str) -> Optional[dict]:
    """Load a previously saved analysis by case_id, or return None."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT payload FROM analyses WHERE case_id = ?",
            (case_id,),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except json.JSONDecodeError:
        return None
