from __future__ import annotations

import re
from typing import Any

from agentops_assessment.agent.planner import PlanStep
from agentops_assessment.agent.state import InMemoryRunStateStore, RunState, StepState
from agentops_assessment.agent.tools import ToolRegistry
from agentops_assessment.backend import database

_DOT_REF_RE = re.compile(r"^\$(.+)")


def _resolve_value(key: str, value: Any, context: dict[str, Any]) -> Any:
    if value is not None:
        if isinstance(value, str):
            m = _DOT_REF_RE.match(value)
            if m:
                parts = m.group(1).split(".")
                node: Any = context
                for part in parts:
                    if isinstance(node, dict):
                        node = node.get(part)
                    else:
                        node = None
                        break
                return node
        return value
    return context.get(key)


def _render_input(template: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return {k: _resolve_value(k, v, context) for k, v in template.items()}


def _safe_summary(obj: Any, max_keys: int = 10) -> Any:
    if isinstance(obj, dict):
        keys = list(obj.keys())[:max_keys]
        return {k: _safe_summary(obj[k], max_keys) for k in keys}
    if isinstance(obj, list):
        return [_safe_summary(item, max_keys) for item in obj[:3]]
    if isinstance(obj, str) and len(obj) > 200:
        return obj[:200] + "..."
    return obj


def _persist_event(run_id: str, event_type: str, tool_name: str, payload: dict[str, Any]) -> None:
    with database.connect() as conn:
        database.init_db(conn)
        database.insert_run_event(conn, run_id, event_type, payload, tool_name=tool_name)


def _persist_audit(actor_id: str, action: str, resource: str, payload: dict[str, Any], decision: str = "allow") -> None:
    with database.connect() as conn:
        database.init_db(conn)
        database.insert_audit_log(conn, actor_id, action, resource, payload, decision=decision)


def _check_cached(run_id: str, tool_name: str) -> dict | None:
    with database.connect() as conn:
        database.init_db(conn)
        row = conn.execute(
            """
            SELECT payload_json FROM run_events
            WHERE run_id = ? AND type = ? AND tool_name = ?
            ORDER BY seq ASC
            """,
            (run_id, "tool.call", tool_name),
        ).fetchone()
        if row:
            payload = database.decode_json(row["payload_json"], {})
            return payload.get("output_summary")
    return None


def _build_result(context: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "sku": context.get("sku"),
        "warehouse": context.get("warehouse"),
        "stock_gap": context.get("stock_gap"),
        "forecast_units_next_14d": context.get("forecast_units_next_14d"),
        "supplier_risk": context.get("supplier_risk"),
        "citations": context.get("citations", []),
    }
    if context.get("approval_draft_id"):
        result["recommended_action"] = "create_replenishment_approval"
        result["approval_draft_id"] = context["approval_draft_id"]
    else:
        result["recommended_action"] = "review_inventory"
    return result


class Executor:
    def __init__(
        self,
        registry: ToolRegistry,
        state_store: InMemoryRunStateStore | None = None,
    ) -> None:
        self.registry = registry
        self.state_store = state_store or InMemoryRunStateStore()

    def execute(
        self,
        run_id: str,
        plan: list[PlanStep],
        context: dict[str, Any],
    ) -> RunState:
        state = RunState(
            run_id=run_id,
            status="running",
            steps=[
                StepState(step_id=s.id, tool_name=s.tool_name, status="pending")
                for s in plan
            ],
        )
        self.state_store.save(state)
        step_map = {s.step_id: s for s in state.steps}
        user_permissions: list[str] = context.get("user_permissions", [])

        for step in plan:
            current = step_map[step.id]

            cached = _check_cached(run_id, step.tool_name)
            if cached is not None:
                current.status = "completed"
                current.output = cached
                context[step.id] = cached
                self.state_store.save(state)
                continue

            current.status = "running"
            self.state_store.save(state)

            try:
                if step.id == "oa" and "oa:approval:write" not in user_permissions:
                    current.status = "skipped"
                    self.state_store.save(state)
                    _persist_event(
                        run_id, "tool.skipped", step.tool_name,
                        {"reason": "missing_oa_approval_write"},
                    )
                    _persist_audit(
                        context.get("user_id", "unknown"),
                        "approval.draft.create",
                        run_id,
                        {"reason": "missing_oa_approval_write"},
                        decision="deny",
                    )
                    continue

                args = _render_input(step.input_template, context)
                result = self.registry.call(step.tool_name, args)

                current.status = "completed"
                current.output = result
                context[step.id] = result
                self.state_store.save(state)

                _persist_event(
                    run_id, "tool.call", step.tool_name,
                    {
                        "args": _safe_summary(args),
                        "output_summary": _safe_summary(result),
                    },
                )

                if step.id == "erp":
                    context["supplier_id"] = result.get("supplier_id")
                    context["warehouse"] = result.get("warehouse")
                    context["stock_gap"] = result.get("stock_gap")
                elif step.id == "bi":
                    context["forecast_units_next_14d"] = result.get("forecast_units_next_14d")
                elif step.id == "supplier":
                    context["supplier_risk"] = result
                elif step.id == "knowledge":
                    context["citations"] = result.get("citations", [])
                elif step.id == "oa":
                    context["approval_draft_id"] = result.get("approval_draft_id")

            except Exception as exc:
                current.status = "failed"
                current.error = str(exc)
                self.state_store.save(state)
                _persist_event(
                    run_id, "tool.call", step.tool_name,
                    {"error": str(exc)},
                )
                if step.id in ("erp", "bi"):
                    state.status = "failed"
                    break

        if state.status != "failed":
            state.status = "completed"
            state.result = _build_result(context)
        self.state_store.save(state)
        return state
