from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentops_assessment.backend import database
from agentops_assessment.agent.planner import PlanStep
from agentops_assessment.agent.state import InMemoryRunStateStore, RunState, StepState
from agentops_assessment.agent.tools import ToolRegistry

ToolEventSink = Callable[[PlanStep, dict[str, Any], dict[str, Any] | None, int, str | None], None]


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
        on_tool_event: ToolEventSink | None = None,
    ) -> RunState:
        """Execute a tool plan, recording step state and final business output."""
        state = RunState(run_id=run_id, status="running")
        outputs: dict[str, dict[str, Any]] = {}
        self.state_store.save(state)
        try:
            for step in plan:
                step_state = StepState(step_id=step.id, tool_name=step.tool_name, status="running")
                state.steps.append(step_state)
                self.state_store.save(state)
                args = _render_template(step.input_template, context)
                result = self.registry.call(step.tool_name, args)
                attempts = self.registry.last_call_attempts.get(step.tool_name, 1)
                result = database.sanitize_for_public(result)
                step_state.status = "completed"
                step_state.output = result
                outputs[step.tool_name] = result
                _merge_tool_context(context, step.tool_name, result)
                if on_tool_event:
                    on_tool_event(step, args, result, attempts, None)
                self.state_store.save(state)
            state.status = "completed"
            state.result = _build_business_result(context, outputs)
            self.state_store.save(state)
            return state
        except Exception as exc:
            safe_error = _safe_error(exc)
            if state.steps:
                state.steps[-1].status = "failed"
                state.steps[-1].error = safe_error
            if on_tool_event and state.steps:
                attempts = self.registry.last_call_attempts.get(state.steps[-1].tool_name, 1)
                on_tool_event(plan[len(state.steps) - 1], args if "args" in locals() else {}, None, attempts, safe_error)
            state.status = "failed"
            self.state_store.save(state)
            return state


def _render_template(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _render_template(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [_render_template(item, context) for item in value]
    if isinstance(value, str) and value.startswith("{") and value.endswith("}"):
        key = value[1:-1]
        if key not in context:
            raise ValueError(f"missing_context:{key}")
        return context[key]
    return value


def _merge_tool_context(context: dict[str, Any], tool_name: str, result: dict[str, Any]) -> None:
    if tool_name == "erp.get_inventory":
        context["sku"] = result.get("sku", context.get("sku"))
        context["warehouse"] = result.get("warehouse")
        context["stock_gap"] = result.get("stock_gap")
        context["supplier_id"] = result.get("supplier_id")
    elif tool_name == "bi.get_sales":
        context["forecast_units_next_14d"] = result.get("forecast_units_next_14d")
        context["stockout_risk"] = result.get("stockout_risk")
    elif tool_name == "knowledge.search":
        context["citations"] = result.get("citations", [])
        context["filtered_doc_ids"] = result.get("filtered_doc_ids", [])
    elif tool_name == "supplier.get_risk":
        context["supplier_risk"] = result
    elif tool_name == "oa.create_approval_draft":
        context["approval_draft_id"] = result.get("approval_draft_id")


def _build_business_result(
    context: dict[str, Any],
    outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    inventory = outputs.get("erp.get_inventory", {})
    sales = outputs.get("bi.get_sales", {})
    supplier_risk = outputs.get("supplier.get_risk", {})
    result: dict[str, Any] = {
        "sku": inventory.get("sku") or context.get("sku"),
        "warehouse": inventory.get("warehouse"),
        "stock_gap": inventory.get("stock_gap"),
        "forecast_units_next_14d": sales.get("forecast_units_next_14d"),
        "supplier_risk": supplier_risk,
        "citations": context.get("citations", []),
        "recommended_action": (
            "create_replenishment_approval"
            if context.get("approval_draft_id")
            else "analysis_only"
        ),
    }
    if context.get("approval_draft_id"):
        result["approval_draft_id"] = context["approval_draft_id"]
    return database.sanitize_for_public(result)


def _safe_error(exc: Exception) -> str:
    text = str(exc) or exc.__class__.__name__
    return database.sanitize_for_public(text)
