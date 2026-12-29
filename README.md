# FinMemAgent Native Runtime

这是 `qiqiqige/FinMemAgent` 的同一主仓库工作树，保留原有 Git 历史和 `origin` 远程地址。当前重构把赛事版本里验证过的结构化检索思想，落成可审计的金融长文档多智能体平台，覆盖财报、研报、监管法规、保险条款和金融合同。

## 当前实现

- 真实 LangGraph 状态图，包含 Planner、Document Agent、Retrieval Agent、Table Analyst、Verifier、Memory Agent 和 Synthesizer 七个逻辑角色
- Pydantic 版本化 handoff 消息，角色契约包含输入、输出、工具权限、Token 预算和失败边界
- 结构保留文档解析，记录文件哈希、页码、章节、坐标、父子块、表格、单位和表格 ID
- 纯 Python BM25 风格索引，支持文档过滤、表格过滤、选项级查询、父块回填和跨文档覆盖
- 独立 `ContextCompressor`，对表格原子聚合、事实覆盖、文档多样性、重复惩罚和 Token 硬限制做可回放选择
- 证据质量门，最终回答只读取经过预算选择和引用校验的证据
- FastAPI 文档上传、对话、Agent manifest、模型健康、RL reward、trace 回放和角色 invoke 接口
- 共享 OpenAI-compatible Qwen endpoint 路由，模型调用由 `ENABLE_MODEL_CALLS=1` 显式开启
- 无金标评测数据契约，DeepSeek 结果保留 source、confidence、is_training_gold 和 eligibility，官方 87 分只作为版本级锚点
- Windows PowerShell 和 Linux 启停、健康检查、GPU 排障脚本

## 运行环境

本机检查已在 `conda activate pytorch` 对应的 Python 3.9.21 中完成。当前结果为 `torch.cuda.is_available() == True`，设备为 NVIDIA GeForce RTX 4060 Laptop GPU，显存约 8 GB。安装过程修复了该环境缺失的 NumPy 元数据，并安装了 LangGraph、LangChain、FastAPI、PyMuPDF、BM25、Qdrant、Redis 和 PostgreSQL 客户端。

```powershell
conda activate pytorch
python -m pip install -r requirements.txt
$env:PYTHONIOENCODING = "utf-8"
python -m pytest -q
```

测试结果以当前工作树为准，最近一次运行是 `303 passed, 13 skipped, 2 warnings`。

## 启动 API

```powershell
conda activate pytorch
.\scripts\windows\start_api.ps1
.\scripts\windows\health_api.ps1
```

Linux CUDA 主机可以运行

```bash
conda activate pytorch
bash scripts/activate_pytorch_gpu.sh
bash scripts/serve_qwen3_vllm.sh
ENABLE_MODEL_CALLS=1 uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

默认 API 为 `http://localhost:8000`，模型 endpoint 为 `http://localhost:8001/v1`。上传文档后，解析产物写入 `runtime/documents`，原始文件写入 `runtime/uploads`。这些目录已加入 Git 忽略规则。

## API

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/health` | 服务、Git commit、索引和模型调用配置 |
| GET | `/v1/agents/manifest` | 七个逻辑 Agent 的结构化契约 |
| POST | `/v1/chat` | LangGraph 证据问答 |
| POST | `/v1/documents` | 上传并解析 PDF、文本或 HTML 文档 |
| GET | `/v1/documents` | 列出已解析文档 |
| GET | `/v1/sessions/{thread_id}/trace` | 回放 handoff、检索、压缩和质量门事件 |
| GET | `/v1/model/health` | OpenAI-compatible endpoint 健康检查 |
| GET | `/v1/infra/health` | PostgreSQL、Redis、Qdrant 和观测端点配置状态 |
| POST | `/v1/rl/reward` | 受引用质量、Token、延迟和工具失败约束的奖励计算 |
| POST | `/v1/agents/{role}/invoke` | 调用指定逻辑 Agent，默认 dry-run |

## 目录

```text
agent/                         原始 FinMemAgent 代码和赛事基线
backend/app/document/          文档模型、解析器和本地解析产物存储
backend/app/retrieval/         BM25 风格索引和选项级检索服务
backend/app/compression/       证据预算压缩器
backend/app/agents/            角色契约、消息总线和模型路由
backend/app/graph/             LangGraph 状态、节点和质量门
backend/app/observability/     TraceEvent 和 TraceStore
backend/app/tools/             Pydantic 工具注册表、表格读取和受限计算
backend/app/eval/              无金标代理指标
backend/app/rl/                奖励、轨迹、bandit 和弱标签契约
experiments/                   独立实验配置、脚本和结果
reports/daily/                 每日工作日志
scripts/windows/               Windows 启停和排障脚本
tests/                         原项目回归测试和新链路测试
data/                          小型 schema/样例数据
```

## 原项目经验的迁移

上游源码经过审计后，父子分块、表格结构恢复、跨页表格关系、选项级查询、跨文档召回、原子事实和证据绑定、贪心证据选择、分层记忆、动态 Token 预算、低质量回退和逐步 trace 被迁移成独立接口。新的运行时不会把旧 `PipelineService` 包装成工具。原仓库代码仍在同一主仓库的 `agent/` 目录中，可用原 commit 历史做基线对照。

## 评测和 RL 边界

公开赛题没有逐题金标。系统把原始问题、DeepSeek 逐题结果、官方版本级 87 分和人工复核样本分开保存。没有人工复核时，报告表格结构完整率、引用定位有效率、跨文档覆盖率、引用支持率、unsupported claim rate、单位一致率、工具成功率、Token/query 和 P95 延迟。RL 先优化检索、回填、表格读取、引用复核和停止动作，奖励门始终检查证据质量。

## 模型部署说明

本机 CUDA 可见性已经验证。尝试安装 `vllm==0.11.0` 时，Windows 构建在打包长路径资源时失败，当前环境没有可导入的 `vllm` 模块。该结果已写入日报。PowerShell 启动脚本会直接报告这一安装阻塞，Linux CUDA 脚本保留真实 vLLM 启动命令。模型权重、API Key 和运行产物均不会提交到 Git。

## 分支和 PR

当前开发分支为 `refactor/native-agent-runtime`，`main` 仍指向原始上游 HEAD。实验目录按 `EXP-001` 到 `EXP-004` 管理，稳定能力通过 PR 合并。PR 模板要求填写背景、架构、实验配置、测试、Token 变化、失败样例、回滚方式和未解决问题。
