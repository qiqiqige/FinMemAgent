from __future__ import annotations

"""Progressive Index — document summarization at index time.

Generates document-level summaries during `build-index` so that
subsequent retrieval can include doc overview context.

Tier 1 of the three-tier summarization system.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any


def generate_doc_summary(
    chunks_texts: list[str],
    doc_id: str,
    domain: str,
    qwen_client: Any | None = None,
) -> str:
    """Generate a 200-character document summary.

    Args:
        chunks_texts: List of chunk texts from the document (sample).
        doc_id: Document identifier.
        domain: Document domain.
        qwen_client: Optional Qwen client for summarization.

    Returns:
        A concise document summary string.
    """
    if not chunks_texts:
        return f"[{doc_id}] 无内容"

    # Sample text: first 3000 chars from the first few chunks
    sample_text = " ".join(chunks_texts[:3])[:3000]

    if qwen_client and qwen_client.available():
        return _qwen_doc_summary(sample_text, doc_id, domain, qwen_client)
    else:
        return _rule_doc_summary(sample_text, doc_id, domain)


def _qwen_doc_summary(
    sample_text: str,
    doc_id: str,
    domain: str,
    qwen_client: Any,
) -> str:
    """Use Qwen to generate a document summary."""
    import re

    messages = [
        {"role": "system", "content": (
            "你是金融文档摘要器。用不超过200字概括文档核心内容。"
            "必须包含：文档类型、主体公司、时间范围、关键财务指标、重要条款概述。"
            "只输出摘要文本，不要JSON格式，不要markdown。"
        )},
        {"role": "user", "content": json.dumps({
            "doc_id": doc_id,
            "domain": domain,
            "sample_text": sample_text,
        }, ensure_ascii=False)},
    ]

    try:
        result = qwen_client.chat_for_stage(
            messages, stage="doc_summary", difficulty="medium",
        )
        summary = result.get("content", "").strip()
        # Clean up: remove quotes, markdown
        summary = re.sub(r"^[\"']|[\"']$", "", summary)
        summary = re.sub(r"^#+\s*", "", summary)
        if len(summary) >= 30:
            return summary[:300]
    except Exception:
        pass

    return _rule_doc_summary(sample_text, doc_id, domain)


def _rule_doc_summary(sample_text: str, doc_id: str, domain: str) -> str:
    """Rule-based fallback: extract first meaningful paragraph as summary."""
    import re

    domain_labels = {
        "financial_reports": "年报",
        "regulatory": "法规",
        "insurance": "保险",
        "financial_contracts": "金融合同",
        "research": "研报",
    }

    label = domain_labels.get(domain, "金融文档")
    # Get first substantial paragraph
    paragraphs = re.split(r"\n{2,}", sample_text)
    for p in paragraphs:
        p = p.strip()
        if len(p) >= 50:
            return f"[{doc_id}] ({label}) {p[:200]}"

    return f"[{doc_id}] ({label}) {sample_text[:200]}"


def add_doc_summaries_to_index(
    index_path: str | Path,
    processed_dir: str | Path,
    qwen_client: Any | None = None,
) -> int:
    """Add document summaries to an existing index.

    Reads chunks from processed_dir, generates summaries, and updates
    the doc_cards table in the SQLite index.

    Args:
        index_path: Path to the SQLite index database.
        processed_dir: Path to processed_data directory.
        qwen_client: Optional Qwen client.

    Returns:
        Number of documents summarized.
    """
    processed_dir = Path(processed_dir)
    index_path = Path(index_path)

    if not index_path.exists():
        return 0

    con = sqlite3.connect(str(index_path))
    con.execute("PRAGMA journal_mode=WAL")

    # Add doc_summary column if it doesn't exist
    try:
        con.execute("ALTER TABLE doc_cards ADD COLUMN doc_summary TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Load chunks per doc
    chunks_path = processed_dir / "chunks.jsonl"
    if not chunks_path.exists():
        con.close()
        return 0

    doc_chunks: dict[str, list[str]] = {}
    with open(chunks_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            c = json.loads(line)
            doc_id = c.get("doc_id", "")
            text = c.get("text", "")
            if doc_id and text:
                if doc_id not in doc_chunks:
                    doc_chunks[doc_id] = []
                doc_chunks[doc_id].append(text)

    # Generate and store summaries
    from agent.utils.progress import ProgressBar
    pbar = ProgressBar(
        total=len(doc_chunks),
        desc="  Summarizing docs",
        width=25,
        unit="docs",
    )

    count = 0
    for doc_id, texts in doc_chunks.items():
        # Get domain
        row = con.execute(
            "SELECT domain FROM doc_cards WHERE doc_id = ?", (doc_id,)
        ).fetchone()
        domain = row[0] if row else ""

        summary = generate_doc_summary(texts, doc_id, domain, qwen_client)
        con.execute(
            "UPDATE doc_cards SET doc_summary = ? WHERE doc_id = ?",
            (summary, doc_id),
        )
        count += 1
        pbar.update()

    pbar.close()
    con.commit()
    con.close()

    return count


def _load_doc_summaries_from_index(index_path: str | Path) -> dict[str, str]:
    """Load pre-computed document summaries from the SQLite index.

    Returns ``{doc_id: summary_text}`` or an empty dict if no summaries exist.
    This is used by the answer pipeline to inject a first-question context
    before session consolidation has accumulated any knowledge.
    """
    index_path = Path(index_path)
    if not index_path.exists():
        return {}

    con = sqlite3.connect(str(index_path))
    summaries: dict[str, str] = {}

    # Check if doc_summary column exists
    cols = [
        row[1] for row in
        con.execute("PRAGMA table_info(doc_cards)").fetchall()
    ]
    if "doc_summary" not in cols:
        con.close()
        return {}

    for row in con.execute("SELECT doc_id, doc_summary FROM doc_cards"):
        doc_id, summary = row
        if summary and summary.strip():
            summaries[doc_id] = summary.strip()

    con.close()
    return summaries
