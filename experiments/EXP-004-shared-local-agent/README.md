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
Windows vLLM importable: False
Transformers CUDA endpoint: verified at http://localhost:18001/v1
vLLM deployment: de-scoped by decision. Transformers is the accepted local runtime.
```

结果写入 `results-2026-12-29.json`。Transformers 已完成一次真实短请求。vLLM 不属于当前项目验收范围。

## 当前路径

Windows Transformers 路线使用 `scripts/windows/start_transformers.ps1`，默认主机端口为 18001。vLLM 脚本保留为历史实验入口，不作为本项目验收目标。

## 验收

- `/v1/model/health` 返回共享 endpoint 的健康信息
- `/v1/agents/manifest` 返回七个角色和共享模型路由
- `/v1/agents/planner/invoke` 在开启 `ENABLE_MODEL_CALLS=1` 后调用真实模型
- `/v1/chat` 的 trace 保留检索、压缩、验证和模型 Token 使用
