# Fin-Mem-Agent：金融长文本稀疏检索推理系统

面向金融长文本问答的无向量 RAG 系统，基于 BM25F 稀疏检索、确定性版面解析、结构导航与逐项真值组装，在 Qwen-only 约束下达到 **87 分**。

## 结果总览

| 版本 | 核心方法 | 正确题数 | Token 消耗 |
|------|---------|:---:|:---:|
| V1 | 财报指标行 + 受限计算 DSL | 62 | 1,030,141 |
| V2 | 文档级穷举验证 + 反证审计 | 67 | 2,292,333 |
| V3 | 原子谓词检索 + 保守融合 | ~68 | 377,650 |
| V4 | 确定性版面解析 + 表格增量索引 | 70 | 312,541 |
| **V5** | **结构导航 + 文档实体绑定 + 逐项真值组装** | **82** | **315,727** |

最终金标得分 **87 分**。V5 相对 V4 净增 12 题，Token 仅增加约 1.0%。

## 问题建模

金融长文本问答面临三重核心挑战：

1. **条款级精确匹配** — 保险条款、监管法规中的例外、但书和期限条件需要对特定条款号进行原子级比对，不可依赖语义近似
2. **结构化数值推理** — 财务报告中的指标对比、增长率计算依赖跨表格、跨年度和跨单位的事实对齐
3. **跨文档证据链** — 债券募集说明书与评级报告、行业研报之间的事实需要联动核验，但不同文档的术语体系不统一

系统将这三种挑战统一建模为 **选项级声明 → 结构化检索 → 真值裁决** 的流水线，每个环节保留原始引用锚点，支持回溯审计。

## 系统架构

```mermaid
flowchart LR
    A["PDF / HTML / TXT"] --> B["确定性解析<br/>PyMuPDF 坐标 + 矢量线"]
    B --> C["财报指标行"]
    B --> D["原子谓词块"]
    B --> E["版面表格行"]
    C --> F["BM25F 稀疏索引<br/>多字段加权"]
    D --> F
    E --> F
    Q["题干 + 选项 + 文档范围"] --> S["选项级文档实体绑定<br/>产品/公司别名映射"]
    S --> R1["谓词真实值检索<br/>支持/反驳查询分离"]
    S --> R2["PageIndex-lite<br/>结构导航补充"]
    F --> R1
    F --> R2
    R1 --> G["证据集合选择<br/>槽位感知去重"]
    R2 --> G
    G --> H["Qwen 逐项判断<br/>true / false / uncertain"]
    H --> I["程序化答案组装<br/>true 入选, uncertain 不进"]
    I --> J["保守融合门禁<br/>人工复核白名单"]
    J --> K["answer.csv + evidence.json + token_usage.json"]
```

### 四层设计

| 层 | 职责 | 关键模块 |
|---|------|---------|
| **解析层** | 将异构文档转换为结构化事实单元 | `preprocess/layout_pdf.py`, `hierarchical_chunking.py`, `financial_rows.py` |
| **索引层** | 构建支持多字段加权查询的稀疏索引 | `index/bm25.py`, `document_index.py` |
| **检索层** | 选项级声明拆解、多路查询、RRF 融合、证据选择 | `retrieve/claims.py`, `claim_retrieval.py`, `fusion.py`, `evidence_selection.py` |
| **推理层** | LLM 逐项真值裁决 + 程序化答案组装 | `reasoning/precise_verifier.py`, `prompts.py`, `option_matrix.py` |

## 核心创新

### 1. 确定性版面解析

不使用 OCR、VLM 或任何非 Qwen 模型。通过 PyMuPDF 读取字符坐标和矢量绘图指令，恢复同一视觉行、双栏阅读块、有框表格和坐标对齐的无线框表格。标题、单位、年度层级表头和跨页续表标记绑定到每个数据行，从根本上消除数值跨列、跨年和单位错配。

**关键数据**：24 个 PDF 解析出 32,663 个版面块，其中 14,302 个结构化表格行，解析失败率为零。

### 2. 原子谓词检索与选项隔离

检索目标从"题目"下沉到"选项级声明"：

- **候选支持查询** — 携带选项中的具体数值、实体和条款号进行定向召回
- **谓词真实值查询** — 剥离候选值，只查询谓词关系（如"同比增长率"），避免错误选项的数值牵引检索方向
- **选项级文档实体绑定** — 数字文档 ID 映射为真实产品名和公司名，选项点名特定实体时只在对应文档中检索，防止跨产品条款串用

### 3. 结构导航 (PageIndex-lite)

借鉴 PageIndex/BookRAG 的"先定位自然结构，再读取局部证据"思路，但不调用模型生成目录。利用长文档天然的分页和章节结构：

- 先定位题干关键词所在页面/章节
- 展开相邻页作为补充候选
- 作为增量旁路叠加在全局 BM25F 召回之上，不删除任何全局命中

这一设计的关键安全措施：结构导航只做加法，不做减法。如果结构定位出错，全局 BM25F 的召回仍然是底线。

### 4. 逐项真值组装与保守发布

每个选项独立发送给 Qwen，要求输出 `true`（该选项应按题干被选中）、`false`（不应被选中）或 `uncertain`（证据不足以确定），同时引用证据行号。

多选答案由程序化规则组装：`true` 的选项拼接为最终答案，`uncertain` 不自动入选。候选答案默认回退上一版本基线，只有经过人工复核、有直接原文证据闭环的变化才会被接受。

在 V4→V5 迭代中，54 个模型候选变化仅接受 14 个有直接原文支撑的变化，其余回退 V4。

## 技术取舍

| 方向 | 采用 | 依据 |
|------|:---:|------|
| BM25F + 字符/词粒度双 tokenizer | ✅ | 合规、可解释；对中文条款号、数值和专名稳定 |
| PageIndex-lite 结构导航 | ✅ | 利用长文档自然结构，无需 embedding，作为增量旁路风险可控 |
| 确定性 PDF 版面解析 | ✅ | 不需要 OCR/VLM，坐标和矢量线可复现，解析零失败 |
| 保守融合门禁 | ✅ | 只有人工复核闭环的变化才发布，弱证据变化自动回退 |
| GraphRAG / LightRAG | ❌ | 题目已有候选文档范围，问题多为局部条款和表格事实，全局图构建收益不足 |
| 全题 PoT + Think + LLM Judge | ❌ | 实验产生 52 题答案漂移，Token 翻倍至 637K 而准确率未提升 |
| 全量 OCR / VLM | ❌ | 主要 PDF 有文字层，视觉抽取需先建立表格门禁，旧视觉候选已验证为净损失 |
| Embedding / 向量数据库 | ❌ | 比赛约束明确禁止 |
| 非 Qwen 模型 | ❌ | 比赛约束限制在线模型为 Qwen 系列 |
| 微调 / LoRA | ❌ | 比赛约束禁止修改基座模型参数 |

## 版本演化逻辑

每个版本解决前一个版本的瓶颈：

```
V1 财报指标行 ──→ V2 发现召回覆盖≠证据密度 ──→ V3 原子粒度的证据精度
    │                                                    │
    └── V4 版面结构信息的增量价值 ←──────────────────────┘
              │
              └── V5 文档结构+实体绑定 → 82/100, 87分
```

- **V1**：证明结构化财务行比扩大普通 Top-K 更有效
- **V2**：保留为负向实验 — 正确率提升但 Token 爆炸，证明"更长上下文 + 更多 Judge"不是有效优化目标
- **V3**：38,544 个原子子块替代 8,110 个粗粒度父块，Token 相对 V2 降低 83.5%
- **V4**：确定性 PDF 版面作为 V3 的增量旁路，32,663 个版面块不替换原文本
- **V5**：结构导航 + 产品/公司实体绑定 + 逐项真值组装，从 V4 的基础上净增 12 题

## 复现指南

### 环境要求

- Windows / Linux / macOS
- Python 3.10+
- 阿里云百炼 API Key（Qwen 系列模型）

```bash
python -m venv .venv
source .venv/bin/activate  # 或 .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env  # 编辑填入 DASHSCOPE_API_KEY
```

### 复现流程

**步骤 1：构建 V3 原子谓词索引**

```bash
python scripts/15_build_hierarchical_index.py
```

**步骤 2：构建 V4 版面增量索引**

```bash
python scripts/19_build_layout_index.py --strict
```

**步骤 3：运行 V5 精确验证器**

```bash
python scripts/16_run_precise_verifier.py \
  --index processed_data/v4_layout/bm25_index.pkl \
  --output-dir outputs/v5_candidate \
  --model qwen3.7-max \
  --workers 8 \
  --no-thinking \
  --structure-navigation \
  --assemble-from-checks \
  --strategy-name v5_structure
```

**步骤 4：保守融合（与 V4 基线）**

```bash
python scripts/21_merge_structure_candidate.py \
  --baseline outputs/v4_layout_final/answer_results.jsonl \
  --candidate outputs/v5_candidate/answer_results.jsonl \
  --reviews configs/v5_structure_reviews.json \
  --output outputs/v5_structure_final/answer_results.jsonl
```

**步骤 5：生成提交文件**

```bash
python scripts/09_eval_answer_devset.py \
  --results outputs/v5_structure_final/answer_results.jsonl \
  --strict

python scripts/04_make_submission.py \
  --results outputs/v5_structure_final/answer_results.jsonl \
  --output-dir outputs/releases/v5 \
  --require-complete

python -m pytest tests/ -q
```

## 仓库结构

```text
agent/
  data/          # 题目加载、文档注册表、产品/公司别名
  preprocess/    # PDF/HTML 解析、原子分块、版面表格、财报指标行
  index/         # BM25/BM25F 索引、分词器
  retrieve/      # 声明构建、多路检索、RRF 融合、证据选择、结构导航
  reasoning/     # 精确验证、计算 DSL、事实账本、提示词模板、答案组装
  compress/      # 规则驱动的证据上下文裁剪
  domain/        # 领域覆盖规则
  evaluation/    # 开发集门禁、保守融合、人工复核配置
  llm/           # 百炼 OpenAI-compatible Qwen 客户端
  io/            # JSONL 读写、提交文件生成、Token 汇总
  runtime/       # 运行时配置、并行执行
scripts/         # 01-21 流水线脚本（预处理→索引→运行→融合→提交）
configs/         # V3/V4/V5 人工复核白名单
devsets/         # 带题面指纹的开发集
tests/           # 单元测试与集成回归
```

## 实验分支

本仓库的 `experimental` 分支记录了从 V14 基线出发的 5 大策略方向探索历程（检索优化、Token 优化、多维融合、批量判断），最高达 V21: 87% / 990K。详见该分支的 README。

## 协作约定

- 不提交 API Key、原始比赛数据、预处理产物和运行输出
- 每次修改检索或压缩策略须在 commit 中记录答案差异和 Token 差异
- 未经完整验证和人工复核的结果不标记得分
- 功能开发使用短生命周期本地分支，合并后删除
