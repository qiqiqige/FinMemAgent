# FinMemAgent

**AFAC2026 赛题四 — 金融长文本Agent 动态记忆压缩与高效问答挑战**

基于 Qwen 模型的金融文档多跳问答系统，支持保险、监管法规、财务报表、金融合同、行业研报五个领域。

## 架构

```
agent/
├── cli.py                  # CLI 入口 (parse-docs / build-index / answer / evaluate)
├── qwen_client.py          # Qwen API 客户端 (DashScope)
├── schemas.py              # 数据模型
├── token_budget.py         # 自适应Token预算分配
├── text_utils.py           # 中文NER/数字解析/实体提取
├── config.py               # YAML 配置加载
├── agent_config.py         # Agent 全局配置
├── concurrency/
│   └── worker_pool.py      # 8线程并发处理器 (7步管线)
├── preprocessing/
│   ├── concurrent_parser.py # PDF/HTML/TXT 并发解析
│   ├── chunk_builder.py     # 语义Chunk构建 (滑动窗口)
│   ├── parse_pdf_v2.py      # PDF 文本抽取+表格识别
│   └── registry.py          # 文档注册表
├── indexing/
│   ├── build_fts.py         # FTS5 + Jieba 双索引构建
│   └── progressive_index.py # 渐进式摘要生成
├── retrieval/
│   ├── retriever.py         # 两阶段检索 (BM25 + Qwen Rerank)
│   ├── question_parser.py   # 查询解析+领域感知权重
│   ├── evidence_builder.py  # 结构化证据组装
│   ├── retrieval_gap.py     # 覆盖率评估+缺口填补
│   └── query_rewriter_v2.py # 查询重写+同义词扩展
├── reasoning/
│   ├── qwen_reasoner.py     # 领域推理+后处理+答案验证
│   ├── model_router.py      # 难度感知模型路由
│   ├── domain_playbooks.py  # 5领域知识库 (规则/指标/陷阱)
│   └── prompts/
│       ├── domain_prompts.py     # 领域专项提示词
│       └── few_shot_examples.py  # 少样本示例
├── memory/
│   ├── consolidation.py     # 会话知识累积
│   └── doc_memory.py        # 文档缓存
├── submission/
│   └── writer.py            # 答案CSV输出
└── utils/
    └── progress.py          # 进度条
```

## 7步推理管线

```
Step 1: 问题解析 → 领域识别 + 查询规划
Step 2: 两阶段检索 → BM25(FTS5+Jieba) + Qwen Rerank
Step 3: 证据组装 → 结构化证据 + 跨文档对比
Step 4: 领域推理 → Qwen 单次推理 (含 Self-Consistency)
Step 5: 答案后处理 → 格式验证 + 矛盾检测 + 字母清洗
Step 6: 自洽验证 → Hard 题目双重推理 (可选)
Step 7: Token追踪 → 预算管理 + 会话记忆累积
```

## 快速开始

```bash
# 安装依赖
pip install -r requirements.txt

# 解析文档 (PDF/HTML/TXT)
python -m agent.cli parse-docs

# 构建索引
python -m agent.cli build-index

# 端到端运行
python -m agent.cli run-pipeline --split A --limit 100

# 或分步运行
python -m agent.cli answer --split A --limit 100
```

## 环境变量

```bash
export DASHSCOPE_API_KEY="your-api-key"
```

## 配置

编辑 `configs/default.yaml` 调整:
- 模型矩阵 (fast / standard / reasoning 三档)
- Token预算
- 并发线程数
- 检索参数

## 领域知识库

`agent/reasoning/domain_playbooks.py` 包含5个领域共250+条专业知识:
- **insurance**: 保险条款分析 (等待期/免赔额/现金价值计算)
- **regulatory**: 法规合规判断 (法条层级/比例阈值/新旧法适用)
- **financial_reports**: 财报分析 (归母净利润/扣非/同比增长)
- **financial_contracts**: 债券合同 (含权条款/增信措施/信用评级)
- **research**: 行业研报 (CAGR/统计口径/市场份额)

## 技术特点

- **Jieba 分词检索**: 预分词双FTS5索引，解决中文BM25不可靠问题
- **双索引并行搜索**: unicode61 字符级 + Jieba 词级联合检索
- **领域感知路由**: 监管hard→reasoning tier，研报easy→fast tier
- **自适应Token预算**: 7维特征估计难度，动态分配证据/推理预算
- **反偏差机制**: Hash平局打破 + 多因素tiebreaker (避免A-bias)
- **Chunk重叠窗口**: 100字符滑动窗口防止信息截断
- **跨文档对比**: 多文档数值事实提取+联合判断

## 许可证

MIT
