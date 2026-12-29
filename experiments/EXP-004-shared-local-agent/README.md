# EXP-004 共享本地模型的多智能体服务

## 目标

通过一个 Qwen3-0.6B OpenAI-compatible endpoint 承载七个逻辑 Agent，避免每个 Agent 重复加载权重。角色边界由 LangGraph 状态、Pydantic handoff、工具权限和 Token 预算表达。

## 已运行检查

```text
conda env: pytorch
Python: 3.9.21
PyTorch CUDA: True
GPU: NVIDIA GeForce RTX 4060 Laptop GPU
GPU count: 1
vLLM importable: False
```

结果写入 `results-2026-12-29.json`。当前没有调用模型，也没有把 GPU 可见性写成模型服务已部署。

## 阻塞

在 Windows 本地尝试安装 `vllm==0.11.0` 时，构建 wheel 在打包长路径资源阶段失败。PowerShell 脚本会给出相同的可定位错误。Linux CUDA 主机仍可直接运行仓库中的 vLLM 启动命令。

## Linux 运行

```bash
conda activate pytorch
python scripts/check_runtime.py --require-gpu
bash scripts/serve_qwen3_vllm.sh
ENABLE_MODEL_CALLS=1 uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

## 验收

- `/v1/model/health` 返回 vLLM `/v1/models` 健康信息
- `/v1/agents/manifest` 返回七个角色和共享模型路由
- `/v1/agents/planner/invoke` 返回真实模型响应
- `/v1/chat` 的 trace 保留检索、压缩、验证和模型 Token 使用
