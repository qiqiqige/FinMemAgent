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

## Windows Transformers 服务

```powershell
conda activate pytorch
.\scripts\windows\start_api.ps1
.\scripts\windows\health_api.ps1
conda run -n pytorch python scripts/download_modelscope.py
.\scripts\windows\start_transformers.ps1
.\scripts\windows\health_transformers.ps1
```

PowerShell 启动脚本直接运行 `backend/app/transformers_server.py`。它使用 Transformers 加载同一个 Qwen 模型进程，并提供 `/v1/models`、`/v1/chat/completions` 和 `/health`。当前 GPU 显存由桌面进程占用时，可以设置 `MODEL_DEVICE=cpu` 做功能 smoke，再切回 `auto` 做 GPU 推理。

## Docker Desktop 和 WSL 2

Docker Desktop 已通过官方 Windows 安装器安装。当前 WSL 发行版为 Ubuntu 2，Docker context 为 `desktop-linux`，Docker Engine 版本为 29.10.2。启动 Docker Desktop 后执行

```powershell
$env:Path = "C:\Program Files\Docker\Docker\resources\bin;$env:Path"
docker compose up -d postgres redis qdrant phoenix
docker compose ps
```

Compose 中的 backend 通过 PostgreSQL checkpoint、Redis retrieval cache、Qdrant server persistence 和 Phoenix OTLP collector 连接。

## WSL vLLM 实验

Windows PowerShell 可以直接调用 Docker Desktop 的 WSL2 GPU backend。模型脚本默认使用主机端口 `18001`，API 默认使用 `18000`，因为部分 Windows 安装会保留 `8000` 和 `8001` 端口。

```powershell
.\scripts\windows\start_vllm_wsl.ps1
```

停止服务使用 `scripts/windows/stop_vllm_wsl.ps1`。

```bash
docker run --rm --gpus all -p 8001:8000 \
  -v "$PWD/models/modelscope:/models" \
  vllm/vllm-openai:latest \
  --model /models/Qwen/Qwen3-0___6B \
  --host 0.0.0.0 --port 8000
```

这条路线保留为 WSL GPU 实验入口。正式开发当前使用已经通过 CUDA smoke 的 Transformers 服务。Windows vLLM wheel 构建曾经失败，WSL Docker vLLM 镜像和启动结果需要单独记录，不能以镜像下载完成替代服务验收。

## 排障

```powershell
.\scripts\windows\troubleshoot.ps1
.\scripts\windows\health_qwen3.ps1
.\scripts\windows\stop_qwen3.ps1
.\scripts\windows\stop_api.ps1
```

模型权重应放在本地模型目录，API Key 只从 `MODEL_API_KEY` 环境变量读取。`.gitignore` 已覆盖权重、运行目录和 `.env`。
