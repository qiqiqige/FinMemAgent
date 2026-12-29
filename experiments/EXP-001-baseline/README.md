# EXP-001 Baseline

目的：在没有标准答案的情况下，建立可复现的工程基线。

## 对照组

- A0 全文输入
- A1 当前父子分块 + BM25F
- A2 A1 + 逐文档召回 + RRF
- A3 A2 + Token 预算 + 证据验证

## 记录指标

- `retrieval_coverage`
- `citation_locator_valid`
- `table_header_integrity`
- `unit_consistency`
- `unsupported_claim_rate`
- `total_tokens`
- `latency_p95_ms`

标准答案缺失时，最终答案只用于人工抽查和失败归因，不能写成准确率提升。
