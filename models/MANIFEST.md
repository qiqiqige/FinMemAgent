# 本地模型清单

## Qwen3-0.6B

- ModelScope ID: `Qwen/Qwen3-0.6B`
- Local snapshot: `models/modelscope/Qwen/Qwen3-0___6B`
- Weight file: `model.safetensors`
- Weight size: 1,503,300,328 bytes
- Official page: https://modelscope.cn/models/Qwen/Qwen3-0.6B/
- Intended use: planner、tool routing、structured-output smoke tests
- Current environment: model downloaded, Transformers inference verified on CUDA in the `pytorch` Conda environment. The `model.safetensors` file is ignored by Git.

模型权重不进入 Git。只提交本清单和下载脚本，避免 PR 携带二进制大文件。
