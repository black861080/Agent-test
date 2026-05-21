from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime

from agentops_assessment.backend import database


def build_dashboard(conn: sqlite3.Connection) -> dict:
    task_count = conn.execute("SELECT COUNT(*) AS c FROM tasks").fetchone()["c"]
    run_count = conn.execute("SELECT COUNT(*) AS c FROM runs").fetchone()["c"]
    failed_count = conn.execute(
        "SELECT COUNT(*) AS c FROM runs WHERE status = 'failed'"
    ).fetchone()["c"]
    completed_count = conn.execute(
        "SELECT COUNT(*) AS c FROM runs WHERE status = 'completed'"
    ).fetchone()["c"]
    token_cost = conn.execute("SELECT COALESCE(SUM(token_cost), 0) AS c FROM runs").fetchone()[
        "c"
    ]
    events = conn.execute("SELECT tool_name FROM run_events WHERE tool_name IS NOT NULL").fetchall()
    tool_counts = Counter(row["tool_name"] for row in events)
    run_rows = conn.execute(
        """
        SELECT id, task_id, status, error, created_at, started_at, finished_at
        FROM runs
        """
    ).fetchall()
    durations = []
    for row in run_rows:
        started = row["started_at"] or row["created_at"]
        finished = row["finished_at"]
        if not finished:
            continue
        durations.append(max(0.0, (_parse_iso(finished) - _parse_iso(started)).total_seconds()))
    recent_failures = conn.execute(
        """
        SELECT id, task_id, error, finished_at, created_at
        FROM runs
        WHERE status = 'failed'
        ORDER BY COALESCE(finished_at, created_at) DESC
        LIMIT 5
        """
    ).fetchall()

    return {
        "task_count": task_count,
        "run_count": run_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "failure_rate": failed_count / run_count if run_count else 0,
        "token_cost": token_cost,
        "average_run_seconds": sum(durations) / len(durations) if durations else 0,
        "tool_call_counts": dict(tool_counts),
        "recent_failures": [
            database.sanitize_for_public(
                {
                    "run_id": row["id"],
                    "task_id": row["task_id"],
                    "error": row["error"],
                    "created_at": row["created_at"],
                    "finished_at": row["finished_at"],
                }
            )
            for row in recent_failures
        ],
        "queue_health": {
            "queued_count": conn.execute(
                "SELECT COUNT(*) AS c FROM runs WHERE status = 'queued'"
            ).fetchone()["c"],
            "running_count": conn.execute(
                "SELECT COUNT(*) AS c FROM runs WHERE status = 'running'"
            ).fetchone()["c"],
        },
        "generated_at": database.now_iso(),
    }


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)
