# EXP-002 Agent Routing

目的：比较规则路由、epsilon-greedy contextual bandit 和模型路由在工具选择上的差异。

## 动作空间

- `search_corpus`
- `read_table`
- `calculate`
- `verify_citation`
- `ask_clarification`
- `finish`

## 安全门

策略不能跳过引用验证、单位检查和预算检查。没有金标时只比较工具调用成功率、重复调用率、证据覆盖和 Token 成本。完成人工标注后再加入答案正确性奖励。
