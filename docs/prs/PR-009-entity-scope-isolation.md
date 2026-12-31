# PR-009 实体、公司、年度、产品和文档版本隔离

## 背景

金融长文档问答中，跨公司、跨年度、跨产品或跨版本混用事实会产生看似合理但不可审计的答案。现有检索主要依赖 doc_ids 和零散 metadata，缺少统一 scope contract 和父块/表格回填守卫。

## 目标

建立可序列化的实体与文档 scope 契约，规范化公司/产品别名和财务期间，稳定生成 scope_key，在检索候选、父块和表格关联处阻断跨 scope 泄漏。字段缺失时触发澄清或显式 allow_unknown，不默认猜测。

## 架构变化

- `backend/app/retrieval/entity_scope_contracts.py` 提供 `EntityRef`、`DocumentScope`、`ScopeQuery`、`ScopeDecision` 和稳定 `scope_key`。
- `backend/app/retrieval/scope_normalizer.py` 提供 FY/年度/季度规范化、公司/产品 alias、文档 scope 构建和查询实体解析 trace。
- `backend/app/retrieval/scope_guard.py` 提供 required/preferred/excluded 决策、unknown/clarification、候选过滤、引用 locator 补全、父块/表格 scope 兼容检查。
- `experiments/EXP-010-entity-scope` 提供合成 scope smoke。

## 实验结果

- 目标测试：`6 passed`。
- 全量回归：`341 passed, 13 skipped, 4 warnings`。
- EXP-010 实测：`scope_match_rate=0.3333`、`cross_scope_leak_rate=0.0`、`version_isolation_rate=1.0`、`scope_metadata_completeness=1.0`、`citation_scope_valid_rate=1.0`、`parent_scope_compatible=1.0`、`cross_scope_parent_blocked=1.0`。
- smoke 使用合成候选，`accuracy`、`qps`、`gpu_deployment` 保持 `null`。

## 失败样例

- required 年度在候选中缺失：拒绝候选并设置 `clarification_required=true`。
- 同一查询面对多个公司/年度 scope：不自动选择，返回 `multiple_scope_candidates`。
- child 与 parent/table 的 scope_key 不同：返回 `related_scope_mismatch`，禁止回填。
- 公司或产品 alias 无法确认：保留 unknown 和低置信度，不静默映射。

## 回滚方式

通过 `ENABLE_SCOPE_GUARD=0` 关闭新守卫，继续使用现有 doc_ids/metadata 过滤。回滚本分支不会删除原始文档或索引数据。

## 尚未解决的问题

- scope guard 尚未接入现有上传 API 和最终 Verifier 默认链路，当前提供独立可测试能力。
- alias table 仍是配置驱动，没有接入企业级主数据或知识图谱。
- 真实跨公司、跨年度压力集和人工复核样本仍需补充。
