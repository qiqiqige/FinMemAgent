from __future__ import annotations

"""Entity index search — company names, regulation names, tickers etc."""

import json
import sqlite3
from pathlib import Path
from typing import Any


def search_entities(
    db_path: str | Path,
    entity_names: list[str] | None = None,
    entity_type: str = "",
    doc_ids: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search entity_index by entity name(s) and/or type.

    Returns list of dicts: entity_id, doc_id, entity_type, entity_name, mentions_json.
    """
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Check if entity_index has data
    row = cur.execute("SELECT COUNT(*) FROM entity_index").fetchone()
    if row[0] == 0:
        con.close()
        return []

    conditions: list[str] = []
    params: list[Any] = []

    if entity_names:
        like_parts = " OR ".join("entity_name LIKE ?" for _ in entity_names)
        conditions.append(f"({like_parts})")
        for name in entity_names:
            params.append(f"%{name}%")

    if entity_type:
        conditions.append("entity_type = ?")
        params.append(entity_type)

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT * FROM entity_index{where} LIMIT ?"
    params.append(limit)

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params).fetchall():
        d = dict(row)
        # Parse mentions_json
        if d.get("mentions_json"):
            try:
                d["mentions"] = json.loads(str(d["mentions_json"]))
            except json.JSONDecodeError:
                d["mentions"] = []
        results.append(d)
    con.close()
    return results


def get_doc_cards(
    db_path: str | Path,
    doc_ids: list[str] | None = None,
    domain: str = "",
) -> list[dict[str, Any]]:
    """Get document cards (for B榜 document resolution)."""
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    tbl_exists = cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='doc_cards'"
    ).fetchone()

    if not tbl_exists:
        con.close()
        return []

    conditions: list[str] = []
    params: list[Any] = []

    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        conditions.append(f"doc_id IN ({placeholders})")
        params.extend(doc_ids)

    if domain:
        conditions.append("domain = ?")
        params.append(domain)

    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT * FROM doc_cards{where}"
    params_for_sql = params[:]

    results: list[dict[str, Any]] = []
    for row in cur.execute(sql, params_for_sql).fetchall():
        d = dict(row)
        if d.get("keywords_json"):
            try:
                d["keywords"] = json.loads(str(d["keywords_json"]))
            except json.JSONDecodeError:
                d["keywords"] = []
        results.append(d)
    con.close()
    return results
