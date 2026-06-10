from __future__ import annotations

import re

from agentops_assessment.agent.executor import Executor
from agentops_assessment.agent.planner import Planner
from agentops_assessment.agent.tools import ToolRegistry
from agentops_assessment.backend import database

_SKU_RE = re.compile(r"SKU-[\w-]+", re.IGNORECASE)


def _extract_sku(prompt: str) -> str | None:
    m = _SKU_RE.search(prompt)
    return m.group(0) if m else None


def execute_run(run_id: str) -> None:
    with database.connect() as conn:
        database.init_db(conn)
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not run:
            return
        task = conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (run["task_id"],)
        ).fetchone()
        if not task:
            return
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?", (run["requested_by"],)
        ).fetchone()
        if not user:
            return

        now = database.now_iso()
        conn.execute(
            "UPDATE runs SET status = ?, started_at = ? WHERE id = ?",
            ("running", now, run_id),
        )
        database.insert_run_event(
            conn, run_id, "run.started", {"message": "Agent execution started."}
        )
        conn.commit()

    prompt = task["prompt"]
    sku = _extract_sku(prompt)
    user_permissions = database.decode_json(user["permissions_json"], [])

    context: dict = {
        "sku": sku,
        "prompt": prompt,
        "user_id": user["id"],
        "user_permissions": user_permissions,
    }

    try:
        planner = Planner()
        plan = planner.create_plan(prompt)
        token_cost = planner.llm.token_cost

        registry = ToolRegistry.with_default_clients()
        executor = Executor(registry=registry)
        state = executor.execute(run_id, plan, context)

        with database.connect() as conn:
            database.init_db(conn)
            now = database.now_iso()
            error = None
            if state.status == "failed":
                for s in state.steps:
                    if s.status == "failed" and s.error:
                        error = s.error
                        break
                if not error:
                    error = "Execution failed"

            conn.execute(
                """
                UPDATE runs
                SET status = ?, result_json = ?, error = ?, token_cost = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    state.status,
                    database.encode_json(state.result) if state.result else None,
                    error,
                    token_cost,
                    now,
                    run_id,
                ),
            )
            database.insert_run_event(
                conn,
                run_id,
                "run.completed" if state.status == "completed" else "run.failed",
                (
                    {"result": state.result}
                    if state.status == "completed"
                    else {"error": error}
                ),
            )

            if context.get("approval_draft_id"):
                database.insert_audit_log(
                    conn,
                    actor_id=user["id"],
                    action="approval.draft.create",
                    resource=run_id,
                    payload={"approval_draft_id": context["approval_draft_id"]},
                    decision="allow",
                )

            conn.commit()

    except Exception as exc:
        with database.connect() as conn:
            database.init_db(conn)
            now = database.now_iso()
            conn.execute(
                "UPDATE runs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                ("failed", str(exc), now, run_id),
            )
            database.insert_run_event(
                conn,
                run_id,
                "run.failed",
                {"error": str(exc)},
            )
            conn.commit()
