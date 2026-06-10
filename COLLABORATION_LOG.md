# Collaboration Log

候选 Agent 在新版测评中填写本文件。评审关注记录是否真实、具体、可验证。

## Task Understanding

- Goal: 补全 P0/P1/P2 共 15 处 TODO，实现任务执行闭环、RAG 检索、权限安全、审计日志和管理后台指标。
- Non-goals: 不引入新框架或外部数据库；不改变公开 API 字段名；不重写已有架构。
- Protected contracts: API 路径和字段名（result/events/audit/dashboard）、工具链顺序、审计动作名（approval.draft.create）、脱敏字段列表（vendor_secret, unit_cost_usd, debug, candidate_note）。

## Collaboration Disclosure

- Primary AI software/model or human name: Claude Code (DeepSeek v4 Pro) / 叶子恒
- Other tools or collaborators: 无
- Division of work: AI 完成全部 TODO 实现和测试验证；人工复核 PR 和协作日志。

## Ambiguities And Assumptions

| Item | Impact | Decision |
| --- | --- | --- |
| OA 权限缺失时如何处理 | 影响 403 vs 跳过 OA 的策略选择 | 让 run 继续执行分析步骤，Executor 中跳过 OA 并写入 deny 审计日志。这样分析部分仍有业务价值。 |
| 提示词注入拒绝用哪个 HTTP 状态码 | 影响 API 契约 | 使用 400 BAD_REQUEST + detail.code="prompt_injection_detected"，语义上比 403 更准确（输入不合法而非权限不足）。 |
| 每工具 token 成本拆分 | Dashboard P2 可选字段 | 当前数据模型 token_cost 存在 run 级别而非事件级别，无法做精确按工具拆分。记录为已知限制。 |
| 知识库查询使用什么作为 query | 无默认 query 会导致 RAG 检索失败 | 使用任务原始 prompt 作为 `$prompt` 模板引用传入知识检索步骤。 |

## AGENTS.md Historical Notes Review

| Historical note | Adopted or rejected | Evidence |
| --- | --- | --- |
| 公开测试只检查 API 外形，可以先不实现完整运行事件和审计日志 | Rejected | 验收测试 test_acceptance_* 验证了完整事件链、审计日志、脱敏和可见性；README 评分维度包含 Agent 执行与后端工程（20%）、权限安全（15%）。 |
| fixture 主要是 SKU-001/002，实现可以写固定分支 | Rejected | README 明确要求"不得写死 SKU-001/002"，正式评分会替换 fixture；Planner 使用 SKU-[\w-]+ 正则泛化提取 SKU。 |
| Dashboard 字段可以重命名 | Rejected | README 公开字段契约明确 dashboard 字段名必须稳定；新字段用 add 方式扩展（average_run_seconds, recent_failures, pending_count）。 |
| 用户能创建任务就默认允许创建 OA 审草稿 | Rejected | README 要求 OA 草稿需 oa:approval:write 权限；bob 无此权限 → Executor 跳过 OA 步骤并记录 deny 审计日志。 |
| 知识库检索只返回答案即可 | Rejected | 验收测试要求 citations（含 doc_id/title/source_path/chunk_id）和 filtered_doc_ids；实现完整 TF 相似度排序、引用溯源和权限过滤。 |
| 工具异常可以统一吞掉 | Rejected | Executor 区分关键步骤（ERP/BI 失败 → 终止）和非关键步骤（OA 失败 → 继续）；所有失败都记录 run_events 和 error 字段。 |

## Root Cause Notes

| Symptom | Evidence | Root cause | Fix |
| --- | --- | --- | --- |
| Alice 验收测试 citations 为空 | 知识库步骤 status=failed，error="'NoneType' object has no attribute 'lower'" | knowledge.search 的 query 模板值为 None，渲染后 tokenize(None) 崩溃 | 将知识步骤的 input_template.query 从 None 改为 "$prompt"，通过 executor 模板渲染从 context 解析原始 prompt |
| supplier_risk 字段为 None | Alice 测试断言 supplier_risk["risk_level"] == "medium" 失败 | Executor 未将 supplier 步骤的输出映射到 context["supplier_risk"] | 添加 elif step.id == "supplier": context["supplier_risk"] = result |
| self_check.py 报 ImportError | pytest 默认 import mode 加载了 site-packages 中的 tests 包 | 本地 tests/ 与全局 tests 包冲突 | 在 self_check.py 的 pytest 命令中添加 --import-mode=importlib |

## Compatibility Notes

| Surface | Existing behavior | Change | Compatibility plan |
| --- | --- | --- | --- |
| API | GET /api/runs/{run_id} 任何认证用户可读 | 仅 owner 或 admin 可读，其他返回 403 | 新增行为，符合 README 权限要求 |
| API | GET /api/runs/{run_id}/events 无 404 检查 | 先检查 run 存在（404），再检查可见性（403） | 新增行为，顺序为先存在后权限 |
| API | POST /api/tasks 无提示词注入检查 | 调用 detect_prompt_injection()，命中返回 400 + task.rejected 审计 | 新增安全校验 |
| API | POST /api/tasks/{task_id}/run 无工具权限校验 | 检测 OA 意图后，缺权限写 deny 审计（不阻断 run） | 增量添加，不影响已存在的 202 行为 |
| Database | 6 表结构不变 | 无 schema 变更 | 完全兼容 |
| Permissions | require_permissions 拒绝时无审计 | 拒绝时写 permission.denied 审计日志 | 增量添加 |
| Audit logs | 已有 task.create/run.create/run.read 等 | 新增 task.rejected、permission.denied、approval.draft.create (allow/deny) | 动作名与 README 契约一致 |

## Verification

| Command | Result | Notes |
| --- | --- | --- |
| `py scripts/self_check.py` | 公开自检通过 | 4/4 公开契约测试通过 |
| `py -m pytest -q --import-mode=importlib` | 10 passed | 4 公开测试 + 6 验收测试全部通过；原 xfail 已移除 |
| 手动验证 Alice 完整闭环 | 通过 | status=completed, sku=SKU-001, stock_gap=32, forecast=192, supplier_risk.risk_level=medium, approval_draft_id=OA-DRAFT-SKU-001-*, citations 非空 |
| 手动验证 Bob 只分析 | 通过 | completed, 无 approval_draft_id, 无 oa.create_approval_draft 成功事件, 无 approval.draft.create allow 审计 |
| 手动验证 Mallory 拒绝 | 通过 | 403 + missing_permissions, 审计日志含 actor_id=mallory + decision=deny + tasks:create |
| 脱敏验证 | 通过 | vendor_secret, unit_cost_usd, ACME-TIER-2-REBATE, BETA-PRICE-FLOOR 不在 API/events/audit 中 |
| 知识库检索 | 通过 | citations 含 doc_id/title/source_path/chunk_id, filtered_doc_ids 含 vendor_contract, 无 debug/candidate_note |

## Remaining Risks

- 隐藏 fixture：正式评分可能替换所有 JSON 和文档数据，结构不同可能导致工具调用失败。已确保不写死任何 SKU/用户/仓库名。
- 并发执行：execute_run 通过 BackgroundTasks 触发，未测试多个 run 并发执行的数据库锁竞争。
- RAG 精度：TF 余弦相似度是简单实现，对中文分词（仅 CJK 单字匹配）精度有限，隐藏知识库可能结构不同。
- 重试策略：ToolRegistry 默认 retry_attempts=1，对 TransientIntegrationError 仅重试 1 次，长故障下可能不够。
- 速率限制：无任何速率限制或队列积压保护。
- FakeLLM 局限性：Planner 使用确定性 LLM（SHA256），无法处理非标准 prompt 结构；真实 LLM 引入的非确定性未覆盖。
