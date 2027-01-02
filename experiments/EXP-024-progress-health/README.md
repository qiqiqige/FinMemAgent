# EXP-024 解析进度、索引进度与模型服务状态解释

本实验验证文档进度状态机、阶段单调性、失败重试幂等、模型健康解释脱敏和前端进度契约。

```bash
python experiments/EXP-024-progress-health/run.py
```

runner 使用临时 JSONL 和合成健康响应，不上传文件、不访问远程模型。真实吞吐、QPS、P95 和 GPU 指标保持 `null`。
