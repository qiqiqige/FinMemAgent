# EXP-006 无金标评测与人工复核闭环

这个实验验证四类评测记录的导入、资格隔离和质量指标聚合。数据是合成 smoke fixture，不能代表真实任务质量，也不能推断官方逐题答案。

## 数据分层

- `raw_question` 代表原始问题和材料
- `weak_label` 代表 DeepSeek 逐题结果
- `official_anchor` 代表版本级官方总分
- `human_review` 代表人工复核样本

运行器必须让 weak label 和 official anchor 保留来源字段，并从逐题 accuracy 和训练金标中排除。只有人工复核且 `is_training_gold=true` 的记录可以进入 accuracy 分母。

## 运行

```powershell
conda run -n pytorch python scripts/run_evaluation.py `
  --input experiments/EXP-006-evaluation-loop/data/smoke_records.jsonl `
  --dataset-version exp006-smoke-v1 `
  --output experiments/EXP-006-evaluation-loop/results/smoke-report.json
```

测试命令如下。

```powershell
conda run -n pytorch python -m pytest -q tests/test_evaluation_review_loop.py
```

结果文件中的 accuracy 只来自 human review 记录。当前 fixture 只提供一条人工复核记录，所有数值都是链路验收数据。
