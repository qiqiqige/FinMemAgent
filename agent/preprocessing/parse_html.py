from __future__ import annotations

"""HTML parser with Qwen-based noise filtering.

Handles ~378 regulatory HTML files under ``raw/regulatory/html/``.
Primary path: send raw HTML to Qwen for clean content extraction.
Fallback: BeautifulSoup with tag-stripping heuristics.
"""

import re
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# BeautifulSoup fallback (no Qwen needed)
# ---------------------------------------------------------------------------

def _parse_html_bs4(html_text: str, doc_id: str) -> list[dict[str, Any]]:
    """Rule-based HTML extraction using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        # Ultimate fallback: strip all tags with regex
        clean = re.sub(r"<[^>]+>", " ", html_text)
        clean = re.sub(r"\s+", " ", clean).strip()
        return [{
            "block_id": f"{doc_id}_b0",
            "doc_id": doc_id,
            "page": 1,
            "text": clean[:50000],
            "block_type": "paragraph",
            "heading_path": [],
        }]

    soup = BeautifulSoup(html_text, "html.parser")

    # Remove noise elements
    for tag_name in ("nav", "footer", "header", "script", "style", "aside",
                      "noscript", "iframe", "form"):
        for tag in soup.find_all(tag_name):
            tag.decompose()

    # Try to extract metadata from <meta> tags
    title = ""
    pub_date = ""
    source_dept = ""

    for meta in soup.find_all("meta"):
        name = (meta.get("name") or "").lower()
        prop = (meta.get("property") or "").lower()
        content = meta.get("content", "")
        if name in ("articletitle", "title") or prop == "og:title":
            title = content
        elif name in ("pubdate", "publishdate", "date"):
            pub_date = content
        elif name in ("contentsource", "source", "author"):
            source_dept = content

    # Try to find main content area
    main = (
        soup.find("div", class_=re.compile(r"article|content|main|text|body", re.I))
        or soup.find("article")
        or soup.find("main")
        or soup.find("body")
        or soup
    )

    # Extract text blocks
    blocks: list[dict[str, Any]] = []
    heading_path: list[str] = []
    bidx = 0

    # Prepend metadata as heading
    meta_text = ""
    if title:
        meta_text = f"标题: {title}"
        if source_dept:
            meta_text += f" | 发布机构: {source_dept}"
        if pub_date:
            meta_text += f" | 日期: {pub_date}"
        blocks.append({
            "block_id": f"{doc_id}_b{bidx}",
            "doc_id": doc_id,
            "page": 1,
            "text": meta_text,
            "block_type": "heading",
            "heading_path": [],
        })
        heading_path.append(title[:80])
        bidx += 1

    # Walk through content tags
    for tag in main.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "td", "th"]):
        text = tag.get_text(strip=True)
        if not text or len(text) < 5:
            continue

        tag_name = tag.name.lower()
        if tag_name.startswith("h"):
            # Update heading path
            level = int(tag_name[1])
            while len(heading_path) >= level:
                heading_path.pop()
            heading_path.append(text[:80])
            block_type = "heading"
        elif tag_name in ("td", "th"):
            block_type = "table"
        else:
            block_type = "paragraph"

        # Detect clause patterns
        if re.search(r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*(?:条|款|节|章)", text):
            block_type = "clause"

        blocks.append({
            "block_id": f"{doc_id}_b{bidx}",
            "doc_id": doc_id,
            "page": 1,
            "text": text,
            "block_type": block_type,
            "heading_path": list(heading_path),
        })
        bidx += 1

    if not blocks:
        # Fallback: dump all visible text
        text = soup.get_text(separator="\n", strip=True)
        blocks.append({
            "block_id": f"{doc_id}_b0",
            "doc_id": doc_id,
            "page": 1,
            "text": text[:50000],
            "block_type": "paragraph",
            "heading_path": [],
        })

    return blocks


# ---------------------------------------------------------------------------
# Qwen-based extraction (primary path)
# ---------------------------------------------------------------------------

def _parse_html_qwen(
    html_text: str,
    doc_id: str,
    qwen_client: Any,
) -> list[dict[str, Any]]:
    """Use Qwen3.6-Flash to extract clean content from raw HTML."""
    import json

    # Truncate very large HTML (Qwen context limits)
    truncated = html_text[:30000] if len(html_text) > 30000 else html_text

    messages = [
        {"role": "system", "content": (
            "你是HTML内容提取器。从网页HTML中提取正文内容，"
            "去除导航栏、侧边栏、页脚、网站标题、版权信息等非正文元素。"
            "保留：法规标题、发布机构、发布日期、条文编号（第X条）、"
            "章节标题、正文条款。"
            "输出JSON格式：{\"title\":\"...\", \"publish_dept\":\"...\", "
            "\"publish_date\":\"...\", \"sections\":[{\"heading\":\"...\", "
            "\"clauses\":[{\"num\":\"第一条\",\"text\":\"...\"}]}]}"
        )},
        {"role": "user", "content": f"文件名: {doc_id}\n\nHTML内容:\n{truncated}"},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="html_extract", difficulty="medium",
        )
    except Exception:
        return []  # will fall back to BS4

    if not data or not isinstance(data, dict):
        return []

    blocks: list[dict[str, Any]] = []
    heading_path: list[str] = []
    bidx = 0

    # Title block
    title = data.get("title", "")
    dept = data.get("publish_dept", "")
    date = data.get("publish_date", "")
    if title or dept or date:
        meta_parts = []
        if title:
            meta_parts.append(f"标题: {title}")
        if dept:
            meta_parts.append(f"发布机构: {dept}")
        if date:
            meta_parts.append(f"日期: {date}")
        blocks.append({
            "block_id": f"{doc_id}_b{bidx}",
            "doc_id": doc_id,
            "page": 1,
            "text": " | ".join(meta_parts),
            "block_type": "heading",
            "heading_path": [],
        })
        if title:
            heading_path.append(title[:80])
        bidx += 1

    # Sections and clauses
    sections = data.get("sections", [])
    if isinstance(sections, list):
        for sec in sections:
            if isinstance(sec, dict):
                sec_heading = sec.get("heading", "")
                if sec_heading:
                    heading_path.append(sec_heading[:80])
                    blocks.append({
                        "block_id": f"{doc_id}_b{bidx}",
                        "doc_id": doc_id,
                        "page": 1,
                        "text": sec_heading,
                        "block_type": "heading",
                        "heading_path": list(heading_path),
                    })
                    bidx += 1

                clauses = sec.get("clauses", [])
                if isinstance(clauses, list):
                    for clause in clauses:
                        if isinstance(clause, dict):
                            cnum = clause.get("num", "")
                            ctext = clause.get("text", "")
                            full = f"{cnum} {ctext}" if cnum else ctext
                            if full.strip():
                                blocks.append({
                                    "block_id": f"{doc_id}_b{bidx}",
                                    "doc_id": doc_id,
                                    "page": 1,
                                    "text": full.strip(),
                                    "block_type": "clause",
                                    "heading_path": list(heading_path),
                                })
                                bidx += 1

                # Pop section heading if we added one
                if sec_heading and heading_path and heading_path[-1] == sec_heading[:80]:
                    heading_path.pop()

    # If Qwen returned no structured data, fall back to BS4
    if not blocks:
        return []

    return blocks


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_html(
    path: str | Path,
    qwen_client: Any | None = None,
) -> list[dict[str, Any]]:
    """Parse an HTML file into structured BlockRecords.

    Args:
        path: Path to the HTML file.
        qwen_client: Optional QwenClient for intelligent extraction.

    Returns:
        List of block dicts compatible with BlockRecord.
    """
    path = Path(path)
    doc_id = path.stem

    try:
        html_text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    if not html_text.strip():
        return []

    # Primary: Qwen-based extraction
    if qwen_client and qwen_client.available():
        blocks = _parse_html_qwen(html_text, doc_id, qwen_client)
        if blocks:
            return blocks

    # Fallback: BeautifulSoup
    return _parse_html_bs4(html_text, doc_id)
