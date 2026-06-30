from __future__ import annotations

"""Table index search for financial table data."""

import json
import sqlite3
from pathlib import Path
from typing import Any


def search_tables(
    db_path: str | Path,
    keywords: str = "",
    metrics: list[str] | None = None,
    doc_ids: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search table_index by caption / header keywords or specific metrics.

    Returns list of dicts: table_id, doc_id, page, caption, headers_json,
    markdown, source_path.
    """
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Check if table_index has data
    row = cur.execute("SELECT COUNT(*) FROM table_index").fetchone()
    if row[0] == 0:
        return _search_chunks_for_tables(cur, keywords, metrics, doc_ids, limit)

    conditions: list[str] = []
    params: list[Any] = []

    if keywords:
        conditions.append("(caption LIKE ? OR markdown LIKE ?)")
        kw = f"%{keywords}%"
        params.extend([kw, kw])

    if metrics:
        metric_conditions = " OR ".join("caption LIKE ?" for _ in metrics)
        conditions.append(f"({metric_conditions})")
        for m in metrics:
            params.append(f"%{m}%")

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT * FROM table_index{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        results.append(dict(row))
    con.close()
    return results


def _search_chunks_for_tables(
    cur: sqlite3.Cursor,
    keywords: str,
    metrics: list[str] | None,
    doc_ids: list[str] | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Fallback: search chunks with chunk_type='table'."""
    conditions = ["chunk_type = 'table'"]
    params: list[Any] = []

    if keywords:
        conditions.append("(text LIKE ?)")
        params.append(f"%{keywords}%")

    if metrics:
        for m in metrics:
            conditions.append("(text LIKE ?)")
            params.append(f"%{m}%")

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = " WHERE " + " AND ".join(conditions)
    sql = f"SELECT chunk_id AS table_id, doc_id, text AS markdown, '' AS caption, 0 AS page FROM chunks{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        results.append(dict(row))
    return results


def search_table_cells(
    db_path: str | Path,
    metric_name: str = "",
    year: int | None = None,
    value_min: float | None = None,
    value_max: float | None = None,
    doc_ids: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search table cells by metric name / year / value range."""
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Check if table_cells table exists
    tbl_exists = cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='table_cells'"
    ).fetchone()

    if not tbl_exists:
        con.close()
        return []

    conditions: list[str] = []
    params: list[Any] = []

    if metric_name:
        conditions.append(
            "(row_header LIKE ? OR col_header LIKE ?)"
        )
        kw = f"%{metric_name}%"
        params.extend([kw, kw])

    if year is not None:
        conditions.append("(row_header LIKE ? OR col_header LIKE ?)")
        year_kw = f"%{year}%"
        params.extend([year_kw, year_kw])

    if value_min is not None:
        conditions.append("norm_value >= ?")
        params.append(value_min)

    if value_max is not None:
        conditions.append("norm_value <= ?")
        params.append(value_max)

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT * FROM table_cells{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        results.append(dict(row))
    con.close()
    return results
