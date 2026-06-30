from __future__ import annotations

"""Clause / article structured index lookup."""

import sqlite3
from pathlib import Path
from typing import Any


def search_clauses(
    db_path: str | Path,
    clause_nums: list[str] | None = None,
    keywords: str = "",
    doc_ids: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search clause_index by clause number(s) or keywords.

    Returns list of dicts with keys: clause_id, doc_id, clause_num,
    clause_text, page, heading_path.
    """
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Check if clause_index has data
    row = cur.execute("SELECT COUNT(*) FROM clause_index").fetchone()
    if row[0] == 0:
        # Fallback: search chunks for clause-like content
        return _search_chunks_for_clauses(cur, clause_nums, keywords, doc_ids, limit)

    conditions: list[str] = []
    params: list[Any] = []

    if clause_nums:
        placeholders = ",".join("?" for _ in clause_nums)
        conditions.append(f"clause_num IN ({placeholders})")
        params.extend(clause_nums)

    if keywords:
        conditions.append("clause_text LIKE ?")
        params.append(f"%{keywords}%")

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT * FROM clause_index{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        results.append(dict(row))
    con.close()
    return results


def _search_chunks_for_clauses(
    cur: sqlite3.Cursor,
    clause_nums: list[str] | None,
    keywords: str,
    doc_ids: list[str] | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Fallback: search chunks table for clause references."""
    conditions: list[str] = []
    params: list[Any] = []

    if clause_nums:
        like_parts = " OR ".join("text LIKE ?" for _ in clause_nums)
        conditions.append(f"({like_parts})")
        for cn in clause_nums:
            params.append(f"%第{cn}条%")

    if keywords:
        conditions.append("text LIKE ?")
        params.append(f"%{keywords}%")

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT chunk_id AS clause_id, doc_id, text AS clause_text, '' AS clause_num FROM chunks{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        results.append(dict(row))
    return results
