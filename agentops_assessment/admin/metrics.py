from __future__ import annotations

import sqlite3
from collections import Counter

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

    # 已补充平均耗时、最近失败、队列积压。按工具成本拆分因数据模型限制（token_cost 为 run 级而非事件级）暂不可行。
    avg_row = conn.execute(
        """
        SELECT AVG(
            CAST(strftime('%s', finished_at) AS REAL) -
            CAST(strftime('%s', started_at) AS REAL)
        ) AS avg_seconds
        FROM runs
        WHERE status IN ('completed', 'failed')
        AND started_at IS NOT NULL AND finished_at IS NOT NULL
        """
    ).fetchone()
    average_run_seconds = round(avg_row["avg_seconds"] or 0.0, 1)

    failure_rows = conn.execute(
        """
        SELECT id, task_id, error, finished_at
        FROM runs
        WHERE status = 'failed'
        ORDER BY finished_at DESC
        LIMIT 10
        """
    ).fetchall()
    recent_failures = [
        {
            "run_id": row["id"],
            "task_id": row["task_id"],
            "error_summary": row["error"][:200] if row["error"] else None,
            "finished_at": row["finished_at"],
        }
        for row in failure_rows
    ]

    pending_count = conn.execute(
        "SELECT COUNT(*) AS c FROM runs WHERE status = 'queued'"
    ).fetchone()["c"]

    return {
        "task_count": task_count,
        "run_count": run_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "failure_rate": failed_count / run_count if run_count else 0,
        "token_cost": token_cost,
        "tool_call_counts": dict(tool_counts),
        "average_run_seconds": average_run_seconds,
        "recent_failures": recent_failures,
        "pending_count": pending_count,
        "generated_at": database.now_iso(),
    }
