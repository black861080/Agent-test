from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agentops_assessment.agent.fake_llm import FakeLLM

_SKU_RE = re.compile(r"SKU-[\w-]+", re.IGNORECASE)

_ANALYSIS_ONLY_KEYWORDS = [
    "只分析", "仅分析", "不创建", "不生成", "无需",
    "不要求", "不要创建", "不要生成", "仅做分析",
    "仅.*分析", "无需.*创建", "无需.*生成",
]


@dataclass(frozen=True)
class PlanStep:
    id: str
    tool_name: str
    description: str
    input_template: dict[str, Any] = field(default_factory=dict)


class Planner:
    def __init__(self, llm: FakeLLM | None = None) -> None:
        self.llm = llm or FakeLLM()

    @staticmethod
    def extract_sku(prompt: str) -> str | None:
        m = _SKU_RE.search(prompt)
        return m.group(0) if m else None

    @staticmethod
    def _is_analysis_only(prompt: str) -> bool:
        for kw in _ANALYSIS_ONLY_KEYWORDS:
            if re.search(kw, prompt):
                return True
        return False

    def create_plan(self, prompt: str, context: dict[str, Any] | None = None) -> list[PlanStep]:
        self.llm.complete(prompt)
        include_oa = not self._is_analysis_only(prompt)

        steps = [
            PlanStep(
                id="erp",
                tool_name="erp.get_inventory",
                description="查询 ERP 库存数据",
                input_template={"sku": None},
            ),
            PlanStep(
                id="bi",
                tool_name="bi.get_sales",
                description="查询 BI 销售和预测数据",
                input_template={"sku": None},
            ),
            PlanStep(
                id="knowledge",
                tool_name="knowledge.search",
                description="检索知识库中的库存处理规则",
                input_template={
                    "query": "$prompt",
                    "user_permissions": None,
                    "top_k": 3,
                },
            ),
            PlanStep(
                id="supplier",
                tool_name="supplier.get_risk",
                description="查询供应商风险信息",
                input_template={"supplier_id": None},
            ),
        ]

        if include_oa:
            steps.append(
                PlanStep(
                    id="oa",
                    tool_name="oa.create_approval_draft",
                    description="生成 OA 补货审批草稿",
                    input_template={
                        "sku": None,
                        "approval_type": "inventory_replenishment",
                        "warehouse": None,
                        "stock_gap": None,
                    },
                )
            )

        return steps
