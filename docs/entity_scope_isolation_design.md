# 实体、公司、年度、产品和文档版本隔离设计

## 目标

为财报、研报、法规、保险条款和金融合同建立统一的实体作用域，阻止不同公司、年度、产品或文档版本的事实在同一答案中无提示地混用。作用域既用于索引 payload，也用于每次检索、父块回填、证据压缩和引用验证。

本项不做实体知识图谱，也不使用模型猜测缺失字段。解析器能观察到的字段写入 metadata，无法确定时保留 unknown 并触发澄清或宽松检索标记。

## 现状与风险

- `DocumentManifest` 只有 domain/version 可选字段，缺少规范化 company/product/fiscal period。
- `DocumentChunk.metadata` 字段不统一，现有 hybrid filter 只能对出现过的字段做匹配。
- `doc_ids` 过滤依赖调用方传入，问题中的公司和年度没有形成结构化 scope。
- 父块回填和表格回填可能跨越同一文档的不同版本，回答阶段没有统一 scope guard。
- 同名公司、简称、产品别名和年度格式没有 canonical ID/alias 审计。

## 作用域契约

### EntityRef

- `entity_type`，如 `company/product/regulator/insurer`
- `canonical_id`
- `display_name`
- `aliases`
- `source`
- `confidence`

### DocumentScope

- `company_id`、`company_name`
- `fiscal_year`、`period_start`、`period_end`
- `product_id`、`product_name`
- `document_id`、`document_version`
- `domain`、`language`、`content_hash`
- `scope_key`，由规范化字段稳定生成
- `scope_confidence`、`ambiguities`

### ScopeQuery

- 原始问题
- 解析出的 `required`、`preferred`、`excluded` 字段
- `allow_unknown`、`clarification_required`
- `scope_key` 和解析 trace

### ScopeDecision

- `allowed`、`reason`
- `matched_fields`、`mismatched_fields`
- `ambiguous_fields`
- `source_scope_key`、`query_scope_key`

## 规范化规则

- 年度统一为整数或标准期间字符串，`2025年年报` 和 `FY2025` 归一为 `2025`，季度保留 `2025Q1`。
- 公司名称保留 display name，同时根据配置的 alias table 生成 canonical company_id。无法确认的简称不强行映射。
- 产品名称、保险计划、法规标题和合同版本分别保留 type 和 canonical id，避免同名跨域复用。
- 文档版本优先使用 manifest.version，其次是发布日期/修订号。内容 hash 始终保留。
- scope_key 对字段排序后哈希，任何字段变化都会产生新 key。

## 处理流程

1. 文档登记时从 manifest、文件名、章节和显式元数据提取 scope 候选，保存原始值和来源。
2. 查询规划时解析公司/年度/产品/版本显式表达，生成 required/preferred/excluded。
3. 检索每个通道都执行 ScopeFilter。required 不匹配的 hit 丢弃，unknown 字段只在 `allow_unknown=true` 时保留并标记。
4. 父块、表格、跨页续表和压缩器回填必须继承 child 的 scope_key。scope 不一致时禁止回填。
5. Verifier 在最终答案前检查所有引用的 scope。混合多个 scope 时必须在答案中显式分组，或者请求澄清。
6. trace 记录解析出的实体、字段来源、别名命中、丢弃原因和澄清原因。

## 失败边界

- 同名公司无法唯一解析：`clarification_required=true`，禁止默认选第一家公司。
- 题目缺少年度但候选文档跨多个年度：标记 `ambiguous_fiscal_year`，允许展示候选但不生成无范围结论。
- 产品/版本字段缺失：不能把 unknown 当成任意匹配，只有显式 `allow_unknown` 才放宽。
- 文档内容 hash 变化：生成新 document_version_key，旧证据不能覆盖新证据。
- 任何 scope guard 异常都以失败或澄清结束，不静默退化到全库检索。

## 工具权限与预算

Scope Agent 只能读取 manifest、metadata、查询文本和结构化过滤工具，不调用答案模型。实体解析默认规则优先，可选轻量 alias lookup。每次查询最多输出 32 个 scope 候选，trace 记录字段级来源和置信度。

## 验收标准

### 功能

- 同一公司不同年度、同一年度不同产品、同一文档不同版本能被稳定区分。
- required scope 在 BM25、vector、structured 三通道一致生效。
- parent/table/cross-page 回填不会跨 scope。
- 同名或年度缺失时正确触发 clarification，而不是猜测。
- 所有证据和引用带 scope_key、content_hash、document_version。

### 质量指标

- `scope_match_rate`
- `cross_scope_leak_rate`
- `ambiguous_query_clarification_rate`
- `version_isolation_rate`
- `scope_metadata_completeness`
- `citation_scope_valid_rate`

无人工金标时只报告固定 smoke 结构指标，不报告答案准确率。

## 实施拆分

- Agent A 负责 `backend/app/retrieval/entity_scope_contracts.py` 和 `backend/app/retrieval/scope_normalizer.py`，只实现作用域/实体契约、别名和年度版本规范化。
- Agent B 负责 `backend/app/retrieval/scope_guard.py`，只实现 candidate/parent/table 的 scope 决策、过滤和 clarification signal。
- Agent C 负责测试、EXP-010、PR 文档和日报，不修改 retrieval 实现文件。

## 回滚

保留现有检索过滤作为兼容基线。通过 `ENABLE_SCOPE_GUARD=0` 关闭新 guard，回到现有 doc_ids/metadata 过滤。任何严格作用域策略都必须先在 shadow mode 记录，不直接改变默认答案生成。
