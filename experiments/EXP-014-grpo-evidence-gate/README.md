# EXP-014 离线 GRPO 证据质量奖励门

该实验验证离线轨迹的分组、奖励分量、证据硬门、advantage smoke 和 reward registry。默认只做规则回放，不发送真实模型请求，也不更新模型权重。

运行方式

```powershell
conda activate pytorch
bash experiments/EXP-014-grpo-evidence-gate/run.sh
```

输入夹具覆盖合格轨迹、引用定位失败、scope 泄漏、unsupported claim、超出 token 预算、澄清正确和混合 scope。`results/smoke-report.json` 保留 gate 原因、奖励分量、group 统计、registry fingerprint 和真实执行标记。

当前结果只代表合成 smoke。未测得的答案准确率、QPS、P95 延迟和 GPU 部署指标保持 `null`。
