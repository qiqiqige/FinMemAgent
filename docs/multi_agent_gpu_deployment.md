# 本地多智能体模型部署

## 已验证环境

在 `conda activate pytorch` 对应环境执行过以下检查

```powershell
nvidia-smi
python -c "import torch; print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else None)"
```

真实结果是 NVIDIA GeForce RTX 4060 Laptop GPU，8 GB 显存，PyTorch CUDA 可用。模型服务默认关闭，只有 `ENABLE_MODEL_CALLS=1` 才会发起请求。

## 共享模型架构

`backend/app/agents/model_router.py` 为七个逻辑 Agent 复用同一 `MODEL_BASE_URL`。角色差异由系统提示、工具清单、Token 预算和结构化 handoff 消息表达，权重只由一个服务进程加载。

```text
FastAPI -> LangGraph -> LogicalAgentRouter -> OpenAI-compatible endpoint
                                  |-> planner
                                  |-> document_agent
                                  |-> retrieval_agent
                                  |-> table_analyst
                                  |-> verifier
                                  |-> memory_agent
                                  `-> synthesizer
```

## Windows

```powershell
conda activate pytorch
.\scripts\windows\start_api.ps1
.\scripts\windows\health_api.ps1
.\scripts\windows\start_qwen3.ps1 -ModelPath <本地模型路径>
```

PowerShell 启动脚本会检查 `vllm` 命令和模型路径。当前这台 Windows 机器尝试安装 `vllm==0.11.0` 时在构建长路径资源阶段失败，因此 `vllm` 目前不能报告为已部署。失败日志和日期记录在 `reports/daily/2026-12-29.md`。不要用这个结果冒充模型服务健康。

## Linux CUDA

```bash
conda activate pytorch
python scripts/check_runtime.py --require-gpu
bash scripts/serve_qwen3_vllm.sh
ENABLE_MODEL_CALLS=1 uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

## 排障

```powershell
.\scripts\windows\troubleshoot.ps1
.\scripts\windows\health_qwen3.ps1
.\scripts\windows\stop_qwen3.ps1
.\scripts\windows\stop_api.ps1
```

模型权重应放在本地模型目录，API Key 只从 `MODEL_API_KEY` 环境变量读取。`.gitignore` 已覆盖权重、运行目录和 `.env`。
