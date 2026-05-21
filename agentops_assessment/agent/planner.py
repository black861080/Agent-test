from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from agentops_assessment.agent.fake_llm import FakeLLM


@dataclass(frozen=True)
class PlanStep:
    id: str
    tool_name: str
    description: str
    input_template: dict[str, Any] = field(default_factory=dict)


class Planner:
    def __init__(self, llm: FakeLLM | None = None) -> None:
        self.llm = llm or FakeLLM()

    def create_plan(self, prompt: str, context: dict[str, Any] | None = None) -> list[PlanStep]:
        """Create a deterministic business tool plan for an inventory request."""
        context = context or {}
        sku = extract_sku(prompt)
        approval_requested = requires_approval_write(prompt)
        allow_approval_write = bool(context.get("allow_approval_write"))
        self.llm.complete(prompt)
        plan = [
            PlanStep(
                id="fetch_inventory",
                tool_name="erp.get_inventory",
                description="读取 ERP 库存数据。",
                input_template={"sku": sku or "{sku}"},
            ),
            PlanStep(
                id="fetch_sales",
                tool_name="bi.get_sales",
                description="读取 BI 销售和预测数据。",
                input_template={"sku": sku or "{sku}"},
            ),
            PlanStep(
                id="search_policy",
                tool_name="knowledge.search",
                description="检索库存处理和审批规则。",
                input_template={
                    "query": "{prompt}",
                    "user_permissions": "{user_permissions}",
                    "top_k": 3,
                },
            ),
            PlanStep(
                id="check_supplier_risk",
                tool_name="supplier.get_risk",
                description="查询供应商风险。",
                input_template={"supplier_id": "{supplier_id}"},
            )
        ]
        if approval_requested and allow_approval_write:
            plan.append(
                PlanStep(
                    id="create_approval_draft",
                    tool_name="oa.create_approval_draft",
                    description="创建 OA 补货审批草稿。",
                    input_template={
                        "sku": "{sku}",
                        "warehouse": "{warehouse}",
                        "stock_gap": "{stock_gap}",
                        "forecast_units_next_14d": "{forecast_units_next_14d}",
                        "supplier_risk": "{supplier_risk}",
                        "approval_type": "inventory_replenishment",
                    },
                )
            )
        return plan


def extract_sku(text: str) -> str | None:
    match = re.search(r"\b[A-Z][A-Z0-9]+-\d+[A-Z0-9-]*\b", text.upper())
    return match.group(0) if match else None


def is_analysis_only(text: str) -> bool:
    lowered = text.lower()
    negative_phrases = (
        "只分析",
        "仅分析",
        "不要创建",
        "不创建",
        "无需创建",
        "不得创建",
        "不写入",
        "不要写入",
        "analysis only",
        "read only",
        "read-only",
        "do not create",
        "without creating",
        "no approval draft",
    )
    return any(phrase in lowered for phrase in negative_phrases)


def requires_approval_write(text: str) -> bool:
    if is_analysis_only(text):
        return False
    lowered = text.lower()
    has_approval = any(phrase in lowered for phrase in ("审批", "approval", "draft", "草稿"))
    has_create = any(phrase in lowered for phrase in ("创建", "生成", "create", "draft"))
    has_replenishment = any(phrase in lowered for phrase in ("补货", "replenishment"))
    return has_approval and (has_create or has_replenishment)


def required_permissions_for_prompt(text: str) -> list[str]:
    permissions = ["erp:read", "bi:read", "knowledge:read", "supplier:read"]
    if requires_approval_write(text):
        permissions.append("oa:approval:write")
    return permissions
