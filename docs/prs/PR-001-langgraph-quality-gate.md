# PR-001 LangGraph quality gate

## 目的

把证据引用率、支持分和 Token 预算变成 LangGraph 的显式门禁，避免低质量结果直接进入 Synthesizer。

## 分支

`refactor/langgraph-agent`

## 变更

- 增加 `quality_gate` 节点
- 将 citation coverage、mean support、Token budget 纳入状态路由
- 失败时进入澄清分支并保留 trace

## 验收

- 空证据任务必须被拦截
- 引用完整且支持分达标时才能进入 Synthesizer
- 不依赖最终答案金标即可验证门禁行为
