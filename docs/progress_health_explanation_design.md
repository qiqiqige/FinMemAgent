# EXP-024 解析进度、索引进度与模型服务状态解释设计

## 背景

上传接口当前同步返回 accepted，前端只能看到“已解析”或失败，无法解释解析、表格重建、索引和向量写入分别进行到哪一步。模型健康接口返回技术字段，用户不知道“不可用”是未启动、鉴权失败、超时还是功能被默认关闭。

## 目标

- 为每个文档建立可轮询的解析和索引进度状态机
- 在 UI 中展示当前阶段、百分比、已处理页数、证据块数和下一步动作
- 将模型健康转换成面向用户的状态、原因、建议和是否可重试
- 失败保留最后成功阶段，支持安全重试，不重复写入文档或索引

## 契约

`ProgressSnapshot` 字段包括 `doc_id`、`phase`、`status`、`progress`、`processed_pages`、`total_pages`、`chunk_count`、`table_count`、`index_count`、`started_at`、`updated_at`、`error_code`、`user_message` 和 `retryable`。

阶段固定为 `queued`、`parsing`、`table_reconstruction`、`indexing_lexical`、`indexing_vector`、`completed`、`failed`。进度必须单调不减，失败不能伪造完成。

`ModelHealthExplanation` 字段包括 `state`、`available`、`model`、`endpoint`、`reason_code`、`user_message`、`next_action`、`retryable` 和 `raw_status`。secret、完整 URL query 和内部异常栈不进入用户响应。

## API

- `GET /v1/documents/{doc_id}/progress` 返回最新 ProgressSnapshot
- `POST /v1/documents/{doc_id}/progress/retry` 只重置可重试失败，不自动重复上传
- `GET /v1/model/health` 在保留现有字段基础上增加 explanation

## 前端流程

- 文档 chip 展示阶段、百分比和失败原因，完成后收起为页数和证据数
- 上传后以有限间隔轮询 progress，离开会话后停止轮询
- 顶部连接状态点击后展示模型状态解释和建议，不展示内部探针细节
- 模型未启用时明确说明“默认关闭真实模型调用”，并保留确定性证据链回答

## 验收指标

- `progress_monotonic_rate`
- `phase_transition_valid_rate`
- `failed_state_explanation_rate`
- `retry_idempotency_rate`
- `model_health_reason_rate`
- `secret_free_user_message_rate`
- `frontend_progress_contract_rate`

没有真实上传吞吐、模型 QPS、P95 或 GPU 运行时数据时保持 `null`。

## 回滚

停用 progress 路由和前端轮询即可回滚，上传和 chat 主链路必须继续可用。模型健康接口的原始字段保持兼容。
