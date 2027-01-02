# PR-021 会话历史、搜索、导出与失败样例回放

## 背景

原有产品只通过浏览器 sessionStorage 保留当前 thread_id，后端只提供 trace 查询。刷新页面后用户无法找回研究问题，也没有导出和失败复核入口。

## 目标

- 让会话成为可搜索、可恢复的产品主对象
- 保存脱敏的问答摘要、文档标识、状态、质量和 trace 计数
- 提供 JSON/Markdown 审计导出
- 失败或降级会话支持默认 dry-run 回放，完成会话拒绝回放
- 在前端以历史抽屉、搜索、导出和“准备回放”动作承载流程

## 架构变化

- `backend/app/sessions/store.py` 提供 SessionRecord、SessionStore、append-only JSONL、workspace 过滤、导出、回放白名单和脱敏
- `backend/app/main.py` 在 chat 完成态和失败态写入摘要，新增 sessions list/detail/export/replay API
- `backend/app/schemas.py` 新增 SessionReplayRequest
- `frontend/index.html` 增加会话历史抽屉和搜索输入
- `frontend/app.js` 增加会话列表、详情加载、Markdown 下载和失败回放 dry-run
- `frontend/styles.css` 增加抽屉和会话卡样式

## 验证结果

- 会话存储专项测试 `6 passed`
- API 和前端契约专项测试 `15 passed`
- EXP-022 smoke 的持久化、搜索、导出、回放、脱敏和前端契约指标均为 `1.0`，`cross_workspace_leak_rate=0.0`
- `real_model_call=false`、`real_remote_api=false`
- 准确率、QPS、P95 和 GPU 指标保持 `null`

## 回滚方式

代码回滚使用 Git revert。运行时可停止读取 `runtime/sessions.jsonl`，原有 chat 和 trace 路由仍保持工作。前端在 sessions API 不可用时只隐藏历史抽屉，不阻断当前对话。

## 尚未解决的问题

- 当前默认存储是本地 JSONL，生产环境应替换为 PostgreSQL session repository
- workspace/user 身份字段已经预留，仍需接入认证中间件上下文
- 浏览器自动化回放和真实多用户并发压测尚未执行
