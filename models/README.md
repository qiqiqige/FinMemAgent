# ModelScope 模型运行说明

推荐首个实验模型 `Qwen/Qwen3-0.6B`。它适合做 Agent 路由、工具选择和结构化输出的快速验证。财报最终答案仍需要更强模型和证据质量门，不能用 0.6B 模型直接替代正式评测模型。

## 复用已有 pytorch Conda 环境

```bash
conda activate pytorch
python scripts/check_runtime.py
python scripts/run_qwen3.py --model-path models/modelscope/models/Qwen--Qwen3-0.6B/snapshots/master
```

如果显存允许，可以启动 OpenAI-compatible vLLM 服务

```bash
bash scripts/serve_qwen3_vllm.sh
```

当前远程工作区未发现 `conda`、CUDA 或 vLLM，因此这里只保留启动脚本和检查脚本，不把 CPU 环境误报成 GPU 部署成功。
