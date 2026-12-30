# 主线

`main` 只保留经过回归测试的原始 FinMemAgent 基线和稳定重构能力。当前开发分支是 `refactor/native-agent-runtime`，没有自动推送或 force push。

稳定能力包括

- LangGraph 状态图和质量门
- Pydantic 七角色 Agent 契约和消息总线
- 文档解析、页码/坐标/表格/父子块对象
- BM25 风格检索、选项级查询、跨文档覆盖和证据去重
- Token 硬预算压缩和原文引用绑定
- FastAPI API、静态前端和 trace 回放
- GPU/模型健康检查和共享 Qwen endpoint 路由
- 无金标评测指标、弱标签元数据和受约束 RL 奖励

模型型号、奖励权重、人工复核结果和未复现实验写入 `experiments/<id>/`。合并前运行 `scripts/windows/run_tests.ps1` 或在 Linux 中执行 `conda run -n pytorch python -m pytest -q`。
