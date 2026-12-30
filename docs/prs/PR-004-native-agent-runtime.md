# PR-004 Native agent runtime and auditable evidence pipeline

## 背景

原仓库是竞赛型金融长文档问答实现。有效思想包括父子分块、子块召回后回填父块、表格结构恢复、跨文档召回、选项级检索、原子事实绑定、分层记忆和动态 Token 预算。本变更把这些思想重写为当前主仓库中的模块化 Agent runtime，不把旧 Pipeline 包装成工具。

## 目标

- 建立可单测的七角色 Agent 契约和类型化 handoff
- 用 LangGraph 编排规划、检索、表格分析、验证和整合
- 在硬 Token 预算下做证据选择和上下文压缩
- 保留 evidence_id、doc/page/table/parent/fact 定位和 trace
- 提供文档上传、聊天、模型健康、Agent invoke、RL reward 和静态前端链路
- 把 DeepSeek 逐题结果作为弱标签，禁止写入训练金标

## 架构变化

- `backend/app/document` 提供 PDF、文本、Markdown、HTML 解析和父子块/表格块模型
- `backend/app/retrieval` 提供词法 BM25 风格索引、选项级查询、过滤和父块回填
- `backend/app/compression/context_policy.py` 实现表格原子聚合、事实/文档覆盖、重复惩罚、父块按需回填和硬预算
- `backend/app/agents` 提供 Pydantic 消息合同、Coordinator 和共享 endpoint 路由
- `backend/app/graph` 使用真实 LangGraph StateGraph。没有导入旧 PipelineService
- `backend/app/observability` 写入可回放 trace。`/ui` 暴露基础上传和对话前端
- `backend/app/infra` 接入 PostgresSaver、Redis cache 和 Qdrant server/local persistence
- `backend/app/observability/telemetry.py` 接入 Phoenix/Langfuse OTLP exporter
- `scripts/windows`、Dockerfile 和 compose 提供启动、停止、健康检查和排障入口
- `frontend` 重构为任务导向单列会话。执行计划内嵌回答流，trace 进入审计抽屉，引用进入证据抽屉，空状态提供场景卡和示例文档。

## 个人贡献

本 PR 在原始 Git 历史上完成，当前提交位于 `refactor/native-agent-runtime`。原始 `main` 仍为 `90437b1`，没有 force push。分支已推送到原仓库，等待合并。

## 实验配置

- 环境 `conda run -n pytorch`
- Python 3.9.21
- PyTorch 2.3.1+cu118
- GPU NVIDIA GeForce RTX 4060 Laptop GPU
- 默认 `ENABLE_MODEL_CALLS=0`
- 目标共享模型 `Qwen/Qwen3-0.6B`
- 实验目录 `experiments/EXP-001-*` 到 `experiments/EXP-005-*`

## 测试结果

- `313 passed, 13 skipped, 4 warnings`
- 前端契约测试 `5 passed`，Node `--check frontend/app.js` 通过
- HTTP smoke 验证 `/health`、`/v1/agents/manifest`、`/v1/model/health`、`/v1/chat` 和 trace
- Docker smoke 验证 PostgreSQL、Redis、Qdrant、Phoenix。checkpoint 表已写入记录，Redis 已命中 retrieval cache，Phoenix `/v1/traces` 返回 200
- Docker backend 镜像已构建并在主机 `18000` 端口启动，容器 `/health` 和 `/v1/chat` smoke 已通过。Windows 保留端口导致 Compose 的传统 8000 绑定失败，因此使用可配置的 `BACKEND_PORT`，默认 18000。
- Qwen3-0.6B Transformers 服务已在 RTX 4060 CUDA 上加载并完成 OpenAI-compatible 请求
- Docker Desktop WSL 数据盘已迁移到 `E:\DockerDesktop\wsl`，C 盘 Docker 路径保留目录联接，迁移前后 VHDX SHA-256 一致，Compose 重启后健康检查通过。
- 本地模型运行时采用 Transformers，不再把 vLLM 作为交付依赖。远程服务器按 API 接入时，使用同一 OpenAI-compatible 模型客户端即可切换 endpoint。
- PEFT、TRL、Datasets 已安装到 `pytorch` 环境，EXP-005 已完成一条 LoRA SFT smoke 训练，输出为 adapter checkpoint。该 smoke 只验证训练链路，不代表质量提升。
- 弱标签导入 100 条，均为 `is_training_gold=false`
- 未虚构准确率、QPS 或线上延迟。单次 Transformers smoke 的 1.811 秒只作为开发观测

## Token 变化

压缩器会记录 candidate/selected token、compression_ratio、covered_facts、selected_documents 和 hard_budget_respected。模型调用前根据剩余预算计算 `max_tokens`，预算不足时拒绝模型调用，保留已验证证据答案。

## 失败样例和阻塞

- Windows 本地安装 `vllm==0.11.0` 在 wheel 构建的长路径资源阶段失败，当前环境无法导入 vLLM。该状态标记为 `EXP-004 blocked`，没有把 dry-run 当成部署结果。
- vLLM 已从当前交付范围移除。生产环境预期接入远程 OpenAI-compatible endpoint，本地开发和策略训练使用 Transformers。
- 无人工复核时，DeepSeek 结果只用于 evaluation/preference candidate，不能证明逐题正确。

## 回滚方式

保留 `main` 在原始提交。回滚本分支只需切回 `main`，或恢复本 PR 文件，不会覆盖原用户提交和远程历史。

## 尚未解决的问题

- 需要人工复核样本后再训练工具选择、停止策略和偏好优化模型
- EXP-005 当前只有合成 smoke 数据，不能推断真实任务上的准确率或收益
