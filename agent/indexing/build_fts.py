from __future__ import annotations

"""Multi-index builder — creates FTS5 and structured indexes from processed JSONL."""

import json
import sqlite3
from pathlib import Path
from typing import Any


def _configure_fts5(con: sqlite3.Connection) -> None:
    """Register custom tokenizer / functions if needed."""
    # Use unicode61 + remove_diacritics for Chinese-compatible tokenization
    pass


def build_index(processed_dir: str | Path, index_path: str | Path) -> str:
    """Build the complete index store from processed data.

    Reads chunks.jsonl, documents.jsonl, document_registry.jsonl
    and builds a SQLite database with FTS5 and structured indexes.

    Returns the path to the built index.
    """
    processed_dir = Path(processed_dir)
    index_path = Path(index_path)
    index_path.parent.mkdir(parents=True, exist_ok=True)

    # Remove existing
    if index_path.exists():
        index_path.unlink()

    con = sqlite3.connect(str(index_path))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")

    # ------------------------------------------------------------------
    # Documents table
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            doc_id TEXT PRIMARY KEY,
            domain TEXT,
            title TEXT,
            source_path TEXT,
            year INTEGER,
            page_count INTEGER
        )
    """)

    # ------------------------------------------------------------------
    # Chunks table
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            domain TEXT,
            pages TEXT,
            heading_path TEXT,
            text TEXT,
            jieba_text TEXT,
            chunk_type TEXT DEFAULT 'paragraph',
            token_estimate INTEGER DEFAULT 0,
            source_path TEXT
        )
    """)

    # ------------------------------------------------------------------
    # FTS5 index with BM25 (original unicode61 for fallback)
    # ------------------------------------------------------------------
    con.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
            chunk_id,
            doc_id,
            domain,
            text,
            content='chunks',
            content_rowid='rowid',
            tokenize='unicode61 remove_diacritics 2'
        )
    """)

    # ------------------------------------------------------------------
    # FTS5 index with Jieba pre-tokenized text
    # ------------------------------------------------------------------
    con.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts_jieba USING fts5(
            chunk_id,
            doc_id,
            domain,
            jieba_text,
            content='chunks',
            content_rowid='rowid',
            tokenize='unicode61'
        )
    """)

    # ------------------------------------------------------------------
    # Clause index
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS clause_index (
            clause_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            clause_num TEXT,
            clause_text TEXT,
            page INTEGER,
            heading_path TEXT
        )
    """)

    # ------------------------------------------------------------------
    # Table index
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS table_index (
            table_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            page INTEGER,
            caption TEXT,
            headers_json TEXT,
            markdown TEXT,
            source_path TEXT
        )
    """)

    # ------------------------------------------------------------------
    # Entity index
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS entity_index (
            entity_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            entity_type TEXT,
            entity_name TEXT,
            mentions_json TEXT
        )
    """)

    # ------------------------------------------------------------------
    # Doc cards (for B榜)
    # ------------------------------------------------------------------
    con.execute("""
        CREATE TABLE IF NOT EXISTS doc_cards (
            doc_id TEXT PRIMARY KEY,
            domain TEXT,
            title TEXT,
            year INTEGER,
            company TEXT,
            product TEXT,
            keywords_json TEXT,
            page_count INTEGER
        )
    """)

    # ------------------------------------------------------------------
    # Populate: documents
    # ------------------------------------------------------------------
    docs_path = processed_dir / "documents.jsonl"
    if docs_path.exists():
        with open(docs_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                con.execute(
                    "INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?)",
                    (
                        d.get("doc_id", ""),
                        d.get("domain", ""),
                        d.get("title", ""),
                        d.get("source_path", ""),
                        d.get("year"),
                        d.get("page_count", 0),
                    ),
                )

    # ------------------------------------------------------------------
    # Populate: chunks + FTS5 (with Jieba tokenization)
    # ------------------------------------------------------------------
    try:
        import jieba
        _JIEBA_AVAILABLE = True
    except ImportError:
        _JIEBA_AVAILABLE = False
        print("[build_fts] jieba not installed — skipping Jieba FTS5 index")

    chunks_path = processed_dir / "chunks.jsonl"
    chunk_count = 0
    if chunks_path.exists():
        with open(chunks_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                c = json.loads(line)
                pages_json = json.dumps(c.get("pages", []), ensure_ascii=False)
                heading_json = json.dumps(c.get("heading_path", []), ensure_ascii=False)
                raw_text = c.get("text", "")

                # Jieba tokenization for Chinese text
                jieba_text = ""
                if _JIEBA_AVAILABLE and raw_text:
                    # Use jieba to segment Chinese text, join with spaces
                    tokens = jieba.lcut(raw_text)
                    jieba_text = " ".join(tokens)

                con.execute(
                    "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        c.get("chunk_id", ""),
                        c.get("doc_id", ""),
                        c.get("domain", ""),
                        pages_json,
                        heading_json,
                        raw_text,
                        jieba_text,
                        c.get("chunk_type", "paragraph"),
                        c.get("token_estimate", len(raw_text)),
                        c.get("source_path", ""),
                    ),
                )
                chunk_count += 1

    # Populate original FTS5 from chunks
    con.execute("INSERT INTO chunk_fts(chunk_id, doc_id, domain, text) "
                 "SELECT chunk_id, doc_id, domain, text FROM chunks")

    # Populate Jieba FTS5 from chunks (if jieba is available)
    if _JIEBA_AVAILABLE:
        con.execute("INSERT INTO chunk_fts_jieba(chunk_id, doc_id, domain, jieba_text) "
                     "SELECT chunk_id, doc_id, domain, jieba_text FROM chunks "
                     "WHERE jieba_text != ''")
        print(f"[build_fts] Jieba FTS5 index built with {chunk_count} chunks")
    else:
        print(f"[build_fts] {chunk_count} chunks indexed (no Jieba)")

    # ------------------------------------------------------------------
    # Populate: clause_index from clauses.jsonl
    # ------------------------------------------------------------------
    clauses_path = processed_dir / "clauses.jsonl"
    if clauses_path.exists():
        with open(clauses_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                c = json.loads(line)
                con.execute(
                    "INSERT OR REPLACE INTO clause_index VALUES (?,?,?,?,?,?)",
                    (
                        c.get("clause_id", ""),
                        c.get("doc_id", ""),
                        c.get("clause_num", ""),
                        c.get("clause_text", ""),
                        c.get("page", 0),
                        c.get("heading_path", ""),
                    ),
                )

    # ------------------------------------------------------------------
    # Populate: table_index from tables.jsonl
    # ------------------------------------------------------------------
    tables_path = processed_dir / "tables.jsonl"
    if tables_path.exists():
        with open(tables_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                t = json.loads(line)
                con.execute(
                    "INSERT OR REPLACE INTO table_index VALUES (?,?,?,?,?,?,?)",
                    (
                        t.get("table_id", ""),
                        t.get("doc_id", ""),
                        t.get("page", 0),
                        t.get("caption", ""),
                        t.get("headers_json", "[]"),
                        t.get("markdown", ""),
                        t.get("source_path", ""),
                    ),
                )

    # ------------------------------------------------------------------
    # Populate: entity_index from entities.jsonl
    # ------------------------------------------------------------------
    entities_path = processed_dir / "entities.jsonl"
    if entities_path.exists():
        with open(entities_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                e = json.loads(line)
                con.execute(
                    "INSERT OR REPLACE INTO entity_index VALUES (?,?,?,?,?)",
                    (
                        e.get("entity_id", ""),
                        e.get("doc_id", ""),
                        e.get("entity_type", ""),
                        e.get("entity_name", ""),
                        e.get("mentions_json", "[]"),
                    ),
                )

    # ------------------------------------------------------------------
    # Populate: document registry → doc_cards
    # ------------------------------------------------------------------
    reg_path = processed_dir / "document_registry.jsonl"
    if reg_path.exists():
        with open(reg_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                doc_id = d.get("doc_id", "")
                # Count pages for this doc from chunks
                row = con.execute(
                    "SELECT COUNT(DISTINCT pages) FROM chunks WHERE doc_id=?",
                    (doc_id,),
                ).fetchone()
                page_count = (row[0] if row else 0) or 0
                # Collect keywords from documents.jsonl
                keywords: list[str] = []
                # Try to get enriched metadata from documents.jsonl
                docs_path_2 = processed_dir / "documents.jsonl"
                if docs_path_2.exists():
                    with open(docs_path_2, "r", encoding="utf-8") as f2:
                        for line2 in f2:
                            line2 = line2.strip()
                            if not line2:
                                continue
                            d2 = json.loads(line2)
                            if d2.get("doc_id") == doc_id:
                                company = d2.get("company", "")
                                product = d2.get("product", "")
                                doc_type = d2.get("doc_type", "")
                                if company:
                                    keywords.append(company)
                                if product:
                                    keywords.append(product)
                                if doc_type:
                                    keywords.append(doc_type)
                                break

                con.execute(
                    "INSERT OR REPLACE INTO doc_cards VALUES (?,?,?,?,?,?,?,?)",
                    (
                        doc_id,
                        d.get("domain", ""),
                        d.get("title", ""),
                        d.get("year"),
                        d.get("company", ""),
                        d.get("product", ""),
                        json.dumps(keywords, ensure_ascii=False),
                        page_count,
                    ),
                )

    con.commit()
    con.close()

    return str(index_path)
