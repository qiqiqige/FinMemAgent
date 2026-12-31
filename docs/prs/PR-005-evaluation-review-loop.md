# PR-005 无金标评测与人工复核闭环

## 背景

公开赛题没有逐题标准答案。DeepSeek 逐题结果可以辅助错误分析和偏好候选，但不能直接成为训练金标。官方 87 分只能作为版本级锚点。

## 目标

- 建立 raw question、weak label、official anchor 和 human review 四类记录契约
- 保留来源、置信度、训练资格、数据版本和输入哈希
- 提供无金标质量指标和可重复报告
- 让逐题 accuracy 只读取人工复核且明确标记为 training gold 的记录

## 架构变化

- `evaluation/review_dataset.py` 提供记录模型、导入、归一化和资格隔离
- `evaluation/quality_metrics.py` 提供引用、表格、事实、单位、工具、Token、延迟和澄清指标
- `scripts/run_evaluation.py` 生成带输入哈希和限制说明的 JSON 报告
- `experiments/EXP-006-evaluation-loop` 提供四类合成 smoke 数据、配置和运行说明
- `tests/test_evaluation_review_loop.py` 覆盖非法金标、官方锚点隔离、无金标 accuracy=null 和指标输出

## 验收结果

- EXP-006 局部测试 `5 passed`
- smoke 报告已生成到 `experiments/EXP-006-evaluation-loop/results/smoke-report.json`
- 四类记录均被识别
- weak label 和 official anchor 未进入逐题 accuracy
- 人工复核样本只有 1 条，accuracy eligible count 为 1
- P95 使用小样本插值并在报告中记录 limitation

## 失败样例和限制

- smoke 数据是合成数据，只证明链路，不代表真实任务质量
- 没有人工复核的样本不会进入逐题 accuracy 或训练金标
- 当前还没有批量导入真实人工复核文件和标注界面

## 回滚方式

删除本 PR 新增的 evaluation 模块、EXP-006 目录和测试即可。线上 chat 逻辑没有修改。
