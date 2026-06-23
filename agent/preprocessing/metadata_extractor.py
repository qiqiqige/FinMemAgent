from __future__ import annotations

"""Document metadata extractor.

Extracts structured metadata (year, company, product) from parsed documents
using a hybrid approach:

1. **Year** — deterministic: filename regex + first-500-chars pattern.
2. **Company / product** — Qwen3.6-Flash batch extraction (first page text).
3. **Fallback** — ``text_utils.extract_entities()`` regex patterns.

Results are written back to the DocumentRegistry and doc_cards table.
"""

import json
import re
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Year extraction (deterministic)
# ---------------------------------------------------------------------------

_YEAR_FILENAME_RE = re.compile(r"(\d{4})")

# Chinese year patterns in text
_YEAR_TEXT_RE = re.compile(
    r"(\d{4})\s*年\s*(?:度|报|财务|报告|数据|第\s*\d+\s*号|修订|版|版次|发布|施行)"
)


def extract_year(doc_id: str, text_sample: str = "") -> int:
    """Extract the most likely document year.

    Priority: meta tags (HTML) > first-page text > filename.
    Returns 0 if no year found.
    """
    # From text
    if text_sample:
        m = _YEAR_TEXT_RE.search(text_sample)
        if m:
            y = int(m.group(1))
            if 1990 <= y <= 2030:
                return y

    # From doc_id / filename
    m = _YEAR_FILENAME_RE.search(doc_id)
    if m:
        y = int(m.group(1))
        if 1990 <= y <= 2030:
            return y

    return 0


# ---------------------------------------------------------------------------
# Company / product extraction (Qwen)
# ---------------------------------------------------------------------------

_EXTRACT_META_PROMPT = (
    "你是金融文档元数据提取器。从文档标题和首段内容中提取结构化信息。"
    "输出JSON: {\"company\":\"主体公司简称\",\"product\":\"产品名称(如有)\","
    "\"doc_type\":\"文档类型(年报/保险合同/法规/研报/招股书等)\"}"
    "若某字段无信息，设为空字符串\"\"。只输出JSON，不要其他文字。"
)


def extract_metadata_qwen(
    doc_id: str,
    text_sample: str,
    qwen_client: Any,
) -> dict[str, str]:
    """Use Qwen to extract company, product, and doc_type.

    Args:
        doc_id: Document identifier.
        text_sample: First ~1000 chars of the document.
        qwen_client: QwenClient instance.

    Returns:
        ``{"company": "", "product": "", "doc_type": ""}``
    """
    messages = [
        {"role": "system", "content": _EXTRACT_META_PROMPT},
        {"role": "user", "content": json.dumps({
            "doc_id": doc_id,
            "text": text_sample[:1500],
        }, ensure_ascii=False)},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="metadata_extract", difficulty="medium",
        )
        return {
            "company": str(data.get("company", "")).strip(),
            "product": str(data.get("product", "")).strip(),
            "doc_type": str(data.get("doc_type", "")).strip(),
        }
    except Exception:
        return {"company": "", "product": "", "doc_type": ""}


# ---------------------------------------------------------------------------
# Rule-based fallback
# ---------------------------------------------------------------------------

# Common Chinese company name patterns
_COMPANY_RE = re.compile(
    r"(?:发行人|上市公司|本公司|公司名称?|集团名称?|投保人|被保险人)[：:]\s*"
    r"([^\n。，；;]{4,40})"
)

# Well-known company short names
_KNOWN_COMPANIES = [
    "比亚迪", "宁德时代", "中国移动", "招商银行", "中国建筑", "美的集团",
    "美的", "BYD", "CATL", "中国平安", "中国人寿", "中国太保",
    "工商银行", "建设银行", "农业银行", "中国银行", "交通银行",
    "中信证券", "华泰证券", "国泰君安", "海通证券", "广发证券",
]


def extract_metadata_rule(text_sample: str) -> dict[str, str]:
    """Rule-based metadata extraction from text.

    Returns ``{"company": "", "product": "", "doc_type": ""}``.
    """
    result: dict[str, str] = {"company": "", "product": "", "doc_type": ""}

    # Company: regex
    m = _COMPANY_RE.search(text_sample)
    if m:
        result["company"] = m.group(1).strip()

    # Company: known name matching
    if not result["company"]:
        for name in _KNOWN_COMPANIES:
            if name in text_sample:
                result["company"] = name
                break

    # doc_type heuristics
    sample_lower = text_sample.lower()
    if any(kw in sample_lower for kw in ["年报", "年度报告", "annual report"]):
        result["doc_type"] = "年报"
    elif any(kw in sample_lower for kw in ["保险", "条款", "保单"]):
        result["doc_type"] = "保险合同"
    elif any(kw in sample_lower for kw in ["法规", "条例", "办法", "准则", "指引"]):
        result["doc_type"] = "法规"
    elif any(kw in sample_lower for kw in ["招股", "募集", "发行"]):
        result["doc_type"] = "招股书"
    elif any(kw in sample_lower for kw in ["研报", "行业研究", "分析报告"]):
        result["doc_type"] = "研报"
    elif any(kw in sample_lower for kw in ["合同", "协议", "契约"]):
        result["doc_type"] = "金融合同"

    return result


# ---------------------------------------------------------------------------
# Batch extraction entry point
# ---------------------------------------------------------------------------

def extract_all_metadata(
    all_docs: list[dict[str, Any]],
    all_blocks: list[dict[str, Any]],
    qwen_client: Any | None = None,
    registry: Any | None = None,
) -> dict[str, dict[str, str]]:
    """Extract metadata for all parsed documents.

    Called once after all documents have been parsed in ``cmd_parse_docs``.

    Args:
        all_docs: List of doc dicts ``{doc_id, domain, title, ...}``.
        all_blocks: List of all block dicts across all docs.
        qwen_client: Optional QwenClient for intelligent extraction.
        registry: Optional DocumentRegistry to update in-place.

    Returns:
        ``{doc_id: {"company":..., "product":..., "doc_type":..., "year": int}}``
    """
    # Build doc_id → first-block text map
    doc_first_text: dict[str, str] = {}
    for b in all_blocks:
        if b["doc_id"] not in doc_first_text:
            doc_first_text[b["doc_id"]] = b.get("text", "")

    results: dict[str, dict[str, str]] = {}

    for doc in all_docs:
        doc_id = doc.get("doc_id", "")
        if not doc_id:
            continue

        text_sample = doc_first_text.get(doc_id, "")

        # Year
        year = extract_year(doc_id, text_sample)
        doc["year"] = year

        # Company / product
        meta: dict[str, str] = {"company": "", "product": "", "doc_type": ""}

        if qwen_client and qwen_client.available():
            meta = extract_metadata_qwen(doc_id, text_sample, qwen_client)

        # Rule-based fallback if Qwen returned empty
        if not meta.get("company"):
            rule_meta = extract_metadata_rule(text_sample)
            if rule_meta["company"]:
                meta["company"] = rule_meta["company"]
            if not meta.get("doc_type") and rule_meta["doc_type"]:
                meta["doc_type"] = rule_meta["doc_type"]

        results[doc_id] = {
            "company": meta.get("company", ""),
            "product": meta.get("product", ""),
            "doc_type": meta.get("doc_type", ""),
            "year": str(year) if year else "",
        }

        # Update registry if available
        if registry is not None and doc_id in getattr(registry, "_docs", {}):
            entry = registry._docs[doc_id]
            entry.company = results[doc_id]["company"]
            entry.product = results[doc_id]["product"]
            entry.year = year

    return results
