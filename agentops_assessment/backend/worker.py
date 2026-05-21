from __future__ import annotations

from typing import Any

from agentops_assessment.agent.executor import Executor
from agentops_assessment.agent.planner import Planner, extract_sku
from agentops_assessment.agent.tools import ToolRegistry
from agentops_assessment.backend import database
from agentops_assessment.backend.seed import fixtures_dir


def execute_run(run_id: str) -> None:
    """Run the deterministic Planner -> Executor flow for a queued run."""
    with database.connect() as conn:
        database.init_db(conn)
        run = conn.execute(
            """
            SELECT runs.*, tasks.prompt, tasks.title, tasks.created_by
            FROM runs
            JOIN tasks ON tasks.id = runs.task_id
            WHERE runs.id = ?
            """,
            (run_id,),
        ).fetchone()
        if not run or run["status"] not in {"queued", "failed"}:
            return
        user = conn.execute("SELECT * FROM users WHERE id = ?", (run["requested_by"],)).fetchone()
        if not user:
            return
        user_permissions = database.decode_json(user["permissions_json"], [])
        sku = extract_sku(run["prompt"])
        if not sku:
            _finish_failed(conn, run_id, "missing_sku")
            return
        now = database.now_iso()
        conn.execute(
            """
            UPDATE runs
            SET status = ?, started_at = ?, error = NULL
            WHERE id = ?
            """,
            ("running", now, run_id),
        )
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
            ("running", now, run["task_id"]),
        )
        conn.commit()

    registry = ToolRegistry.with_default_clients(fixtures_dir=fixtures_dir(), retry_attempts=2)
    planner = Planner()
    context = {
        "prompt": run["prompt"],
        "sku": sku,
        "user_permissions": user_permissions,
        "allow_approval_write": "oa:approval:write" in user_permissions,
    }
    plan = planner.create_plan(run["prompt"], context)

    def persist_tool_event(
        step,
        args: dict[str, Any],
        result: dict[str, Any] | None,
        attempts: int,
        error: str | None,
    ) -> None:
        payload: dict[str, Any] = {"args": args, "attempts": attempts}
        if error:
            payload["error"] = error
        else:
            payload["result"] = result or {}
        with database.connect() as event_conn:
            database.init_db(event_conn)
            database.insert_run_event(
                event_conn,
                run_id,
                "tool.call",
                payload,
                tool_name=step.tool_name,
            )
            database.insert_audit_log(
                event_conn,
                actor_id=run["requested_by"],
                action="tool.call",
                resource=step.tool_name,
                payload={"run_id": run_id, **payload},
            )
            if step.tool_name == "oa.create_approval_draft" and result and not error:
                database.insert_audit_log(
                    event_conn,
                    actor_id=run["requested_by"],
                    action="approval.draft.create",
                    resource=result["approval_draft_id"],
                    payload={
                        "run_id": run_id,
                        "task_id": run["task_id"],
                        "sku": context.get("sku"),
                        "approval_type": result.get("approval_type"),
                    },
                )

    executor = Executor(registry)
    state = executor.execute(run_id, plan, context, on_tool_event=persist_tool_event)

    with database.connect() as conn:
        database.init_db(conn)
        finished_at = database.now_iso()
        token_cost = planner.llm.complete(run["prompt"])["prompt_tokens"] + 24
        if state.status == "completed":
            conn.execute(
                """
                UPDATE runs
                SET status = ?, result_json = ?, error = NULL, token_cost = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    "completed",
                    database.encode_json(database.sanitize_for_public(state.result or {})),
                    token_cost,
                    finished_at,
                    run_id,
                ),
            )
            conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                ("completed", finished_at, run["task_id"]),
            )
        else:
            error = next((step.error for step in state.steps if step.error), "run_failed")
            conn.execute(
                """
                UPDATE runs
                SET status = ?, error = ?, token_cost = ?, finished_at = ?
                WHERE id = ?
                """,
                ("failed", error, token_cost, finished_at, run_id),
            )
            conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                ("failed", finished_at, run["task_id"]),
            )
        conn.commit()


def _finish_failed(conn, run_id: str, error: str) -> None:
    now = database.now_iso()
    run = conn.execute("SELECT task_id FROM runs WHERE id = ?", (run_id,)).fetchone()
    conn.execute(
        """
        UPDATE runs
        SET status = ?, error = ?, finished_at = ?
        WHERE id = ?
        """,
        ("failed", database.sanitize_for_public(error), now, run_id),
    )
    if run:
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
            ("failed", now, run["task_id"]),
        )
    conn.commit()
