# FinGraph Insight 协作约定

## 分支

- `main` 只接受通过回归门禁的稳定代码
- `refactor/*` 用于主线架构重构
- `experiment/EXP-*` 用于可回放实验
- `docs/*` 用于技术调研、日报和方案文档

实验分支不得直接改写主线指标。实验结果必须写入 `experiments/<id>/`，并记录数据版本、模型版本、随机种子、配置、运行命令和失败样例。

## 提交

```text
<scope>: <short action>

Experiment: EXP-xxx
Evidence: <report or trace path>
```

## PR

每个 PR 需要说明问题、实验、结果和回滚方式。合并前至少通过单元测试、配置检查和一组固定金标回归。
