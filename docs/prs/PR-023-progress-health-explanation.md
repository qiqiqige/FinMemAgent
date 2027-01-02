# PR-023 解析进度、索引进度与模型服务状态解释

## 背景

上传是同步接口，前端无法解释解析、表格恢复和索引阶段。模型健康响应包含内部字段，用户无法判断服务未启用、不可达还是可继续使用证据链。

## 目标

- 建立 queued、parsing、table_reconstruction、indexing_lexical、indexing_vector、completed、failed 状态机
- 提供文档 progress 查询和失败重试入口
- 将模型健康响应补充为 user-safe explanation
- 前端显示文档阶段、百分比、模型状态和下一步建议

## 架构变化

- `backend/app/document/progress.py` 提供 ProgressSnapshot、ProgressStore 和单调转换校验
- `backend/app/model_health.py` 提供 endpoint 脱敏和健康原因解释
- `backend/app/main.py` 在上传流程写入进度，新增 progress/retry API，扩展 model health
- `frontend/app.js` 轮询文档进度并展示用户状态，`frontend/index.html` 增加模型解释区域，`styles.css` 增加状态样式
- `experiments/EXP-024-progress-health` 提供离线 smoke

## 验证结果

- 进度、健康和前端专项测试 `12 passed`
- smoke 的进度单调、阶段转换、失败解释、重试幂等、健康原因、脱敏和前端契约指标为 `1.0`
- `real_upload=false`、`real_model_call=false`，准确率、QPS、P95 和 GPU 指标保持 `null`

## 回滚方式

回滚 progress 路由和前端轮询即可恢复原有上传主链路。模型 health 原字段保持兼容，新增 explanation 字段可由客户端忽略。

## 尚未解决的问题

- 当前上传仍是同步处理，进度用于解释和审计，生产环境可切换到后台队列
- 未执行真实大文件上传吞吐和浏览器轮询压测
- 模型服务不可用时只提供证据链降级说明，不自动拉起服务
