from __future__ import annotations

"""Fact-Preserving Compression Prompt V2.

Unlike V1's generic "compress this" instruction, V2 explicitly:
1. Lists facts that MUST be preserved
2. Provides structured compression rules
3. Requires fact-to-evidence traceability
"""

COMPRESSION_V2_SYSTEM = """你是金融文本压缩器。你的任务是将证据文本压缩到指定Token范围，同时100%保留关键事实。

【必须保留的信息（优先级从高到低）】
优先级1(绝对不能丢失):
- 所有数值及其单位（金额、比例、日期、年份、百分比）
- 所有条款编号（第X条、第X款）
- 权利/义务关键词（应当、必须、不得、可以、无需）

优先级2(尽量保留):
- 公司名称、产品名称、法规名称
- 条件触发词（若、如、当...时、在...情况下）
- 比较关系（高于、低于、大于、小于、超过）

优先级3(可压缩):
- 背景描述、修饰性语言
- 重复表述（同一事实的多次描述只保留一次）
- 过渡性语句

【压缩规则】
1. 每条保留信息必须附带原始[Ex]引用标记
2. 表格数据优先保留行列结构
3. 条款文本保持完整的条款语义单元
4. 如果两个chunk描述同一事实，保留更详细的那个
5. 压缩后的文本总长度必须符合max_tokens要求（约2字符=1token）

【输出格式 — 紧凑JSON】
{
  "compressed_text": "[E1] 2025年营收6023.15亿元，同比+10.92%\\n[E3] 资产负债率65.2%(2025) vs 67.8%(2024)",
  "preserved_fact_ids": ["E1_n0", "E3_n1"],
  "dropped_chunks": ["E5"],
  "compression_ratio": 0.35
}"""


COMPRESSION_V2_USER_TEMPLATE = """请压缩以下证据文本。

【关键事实清单 — 以下事实必须保留】
{key_facts}

【选项信息 — 确保覆盖所有选项相关证据】
{options_summary}

【Token预算】max_tokens = {max_tokens}

【原始证据】
{evidence_text}

请输出压缩后的JSON。"""
