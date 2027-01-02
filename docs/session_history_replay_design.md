# EXP-022 会话历史、搜索、导出与失败样例回放设计

## 背景

当前 `thread_id` 只用于一次请求和 trace 查询，用户刷新页面后无法找回问题，回答也没有可下载的审计包。失败状态没有单独的回放入口，排查依赖手工复制请求。

## 目标

把会话作为产品主对象，提供可检索的历史列表、会话详情、证据链导出和受控失败回放。历史只保存脱敏后的问答摘要、文档标识、状态和 trace 引用，原始 secret 不进入会话索引。

## 契约

`SessionRecord` 必须包含 `thread_id`、`title`、`created_at`、`updated_at`、`status`、`query_count`、`document_ids`、`last_query`、`last_answer`、`failure_code`、`trace_event_count` 和 `quality`。

`SessionStore` 暴露 `upsert`、`get`、`list`、`search`、`export` 和 `replay_payload`。JSONL 作为本地实现，写入采用 append-only 事件，读取按 `thread_id` 合并。后续可替换 PostgreSQL，不改变 API。

## API

- `GET /v1/sessions?query=&status=&limit=` 返回最近会话和搜索命中
- `GET /v1/sessions/{thread_id}` 返回会话摘要和最近回答
- `GET /v1/sessions/{thread_id}/export?format=json|markdown` 返回可下载审计包
- `POST /v1/sessions/{thread_id}/replay` 仅允许失败或降级会话，返回脱敏的原始请求 payload，不自动调用模型
- 原有 `GET /v1/sessions/{thread_id}/trace` 保持兼容

## 前端流程

- 顶部会话入口打开历史抽屉，搜索框支持问题、标题和文档名
- 会话项显示状态、更新时间、文档数和质量标记
- 会话详情页仍是单列对话，导出和失败回放在回答操作区
- 回放先展示“将重新执行的参数”，用户确认后复用现有输入区，不在后台静默发请求
- 失败样例保留用户问题和已有证据，清楚区分“重新检索”和“仅查看原 trace”

## 安全与边界

- 只存 `doc_id` 和脱敏文件名，不存 token、API key 或完整上传内容
- replay 默认 dry-run，必须显式 `execute=true` 才提交到 chat pipeline
- workspace/用户隔离字段预留在 record，跨 workspace 查询返回空结果
- 导出只读取已验证 evidence 和 trace，不能凭摘要生成新结论

## 验收指标

- `session_persist_rate`
- `history_search_hit_rate`
- `export_schema_valid_rate`
- `failed_replay_dry_run_rate`
- `secret_redaction_rate`
- `cross_workspace_leak_rate`
- `frontend_history_contract_rate`

准确率、QPS、P95 和 GPU 指标没有真实服务压测时保持 `null`。实验必须提供 README、config、run.sh、results 和 PR 文档。

## 回滚

移除 session API 路由并停止写入 session JSONL 即可回滚。已有 trace 和 chat 行为保持兼容，前端在 API 不可用时隐藏历史入口并保留当前会话。
