# ModelScope 模型运行说明

推荐首个实验模型 `Qwen/Qwen3-0.6B`。它适合做 Agent 路由、工具选择和结构化输出的快速验证。财报最终答案仍需要更强模型和证据质量门，不能用 0.6B 模型直接替代正式评测模型。

## 复用已有 pytorch Conda 环境

```bash
conda activate pytorch
python scripts/check_runtime.py
python scripts/run_qwen3.py --model-path models/modelscope/Qwen/Qwen3-0___6B
```

如果显存允许，可以启动 OpenAI-compatible vLLM 服务

```bash
bash scripts/serve_qwen3_vllm.sh
```

当前本机 `pytorch` Conda 环境已经验证 CUDA 推理，Qwen3-0.6B 的 Transformers 服务提供真实的 OpenAI-compatible 请求。vLLM 只在 WSL Docker 路线中单独验收，不能把镜像下载中或启动失败写成已部署。
