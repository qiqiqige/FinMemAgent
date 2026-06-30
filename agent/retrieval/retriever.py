from __future__ import annotations

"""Two-stage retrieval engine: BM25 broad recall → Qwen relevance rerank.

Stage 1 (BM25): FTS5 + clause/table/entity index multi-path search
               with query expansion for broad recall (top-30 per path).
Stage 2 (Qwen): Pointwise relevance scoring with coverage-aware selection
               to produce top-12 most relevant, well-distributed chunks.

This replaces the single-stage BM25-only retrieval with a rerank-based
approach that significantly improves retrieval precision.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

from agent.indexing.structured_index import search_clauses
from agent.indexing.table_index import search_tables
from agent.indexing.entity_index import search_entities
from agent.retrieval.question_parser import get_domain_search_weights, expand_query_terms
from agent.retrieval.qwen_reranker import rerank_with_qwen
from agent.schemas import QueryPlan, QuestionRecord
from agent.text_utils import tokenize

# RRF constant (industry standard k=60)
_RRF_K = 60


def _rrf_fusion(
    path_results: dict[str, list[dict[str, Any]]],
    weights: dict[str, float],
) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion: combine multi-path results by rank position."""
    chunk_scores: dict[str, tuple[float, dict[str, Any]]] = {}

    for path_name, chunks in path_results.items():
        w = weights.get(path_name, 0.1)
        for rank, chunk in enumerate(chunks):
            cid = chunk.get("chunk_id", str(rank))
            rrf_score = w / (_RRF_K + rank + 1)
            if cid in chunk_scores:
                prev_score, prev_chunk = chunk_scores[cid]
                chunk_scores[cid] = (prev_score + rrf_score, prev_chunk)
            else:
                chunk_scores[cid] = (rrf_score, chunk)

    merged = []
    for cid, (score, chunk) in sorted(
        chunk_scores.items(), key=lambda x: x[1][0], reverse=True
    ):
        chunk["_rrf_score"] = score
        merged.append(chunk)

    return merged


def _fts_query(text: str, max_terms: int = 24) -> str:
    """Build FTS5 query from text tokens (character-based)."""
    tokens = tokenize(text)
    if not tokens:
        return '""'
    return " OR ".join(f'"{t}"' for t in tokens[:max_terms])


def _jieba_fts_query(text: str, max_terms: int = 24) -> str | None:
    """Build FTS5 query from Jieba-segmented text tokens.

    Returns None if jieba is not available.
    """
    try:
        import jieba
    except ImportError:
        return None
    # Use lcut_for_search for better recall (splits compounds)
    tokens = jieba.lcut_for_search(text)
    # Filter very short tokens
    tokens = [t.strip() for t in tokens if len(t.strip()) >= 1]
    if not tokens:
        return None
    return " OR ".join(f'"{t}"' for t in tokens[:max_terms])


class Retriever:
    """Two-stage retrieval engine for financial documents.

    Stage 1: BM25/FTS5 broad recall (multi-path)
    Stage 2: Qwen relevance reranking
    """

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)

    # ------------------------------------------------------------------
    # Stage 1: BM25 Broad Recall
    # ------------------------------------------------------------------

    def _fts_search(
        self,
        query: str,
        doc_ids: list[str] | None = None,
        domain: str | None = None,
        limit: int = 30,
        expand_query: bool = False,
    ) -> list[dict[str, Any]]:
        """FTS5 full-text search with optional query expansion.

        Stage 1 broad recall — uses larger limit (30) to feed Stage 2.
        Searches BOTH original unicode61 index and Jieba-tokenized index,
        merging results with the best score from either index.
        """
        queries = [query]
        if expand_query and domain:
            expanded = expand_query_terms(query, domain, use_qwen=False)
            queries = expanded if expanded else [query]

        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        cur = con.cursor()

        all_results: dict[str, tuple[dict[str, Any], float]] = {}

        # Check if Jieba index exists
        jieba_available = False
        try:
            cur.execute("SELECT 1 FROM chunk_fts_jieba LIMIT 1")
            jieba_available = True
        except sqlite3.OperationalError:
            pass

        for q in queries:
            # Build search queries for both indexes
            fts_queries = [("chunk_fts", _fts_query(q))]  # Original unicode61

            # Jieba FTS5 query (if available)
            if jieba_available:
                jieba_q = _jieba_fts_query(q)
                if jieba_q:
                    fts_queries.append(("chunk_fts_jieba", jieba_q))

            for index_name, fts in fts_queries:
                params: list[Any] = [fts]
                conditions: list[str] = []

                if doc_ids:
                    placeholders = ",".join("?" for _ in doc_ids)
                    conditions.append(f"doc_id IN ({placeholders})")
                    params.extend(doc_ids)

                if domain:
                    conditions.append("domain = ?")
                    params.append(domain)

                where = (" AND " + " AND ".join(conditions)) if conditions else ""
                # Use correct column name for each index
                text_col = "jieba_text" if index_name == "chunk_fts_jieba" else "text"
                sql = (
                    f"SELECT chunk_id, doc_id, domain, {text_col}, bm25({index_name}) AS score "
                    f"FROM {index_name} WHERE {index_name} MATCH ?{where} "
                    f"ORDER BY score LIMIT ?"
                )
                params.append(limit)

                try:
                    rows = cur.execute(sql, params).fetchall()
                except sqlite3.OperationalError:
                    rows = []

                for row in rows:
                    chunk = cur.execute(
                        "SELECT * FROM chunks WHERE chunk_id = ?", (row["chunk_id"],)
                    ).fetchone()
                    if not chunk:
                        continue
                    cid = chunk["chunk_id"]
                    score = row["score"]
                    if cid not in all_results or score > all_results[cid][1]:
                        all_results[cid] = (self._row_to_chunk(chunk, score), score)

        # Fallback: no FTS results → search by domain+doc_ids only
        if not all_results:
            for chunk in self._fallback_search(cur, doc_ids, domain, limit):
                cid = chunk.get("chunk_id", "")
                if cid not in all_results:
                    all_results[cid] = (chunk, 0)

        con.close()

        # Sort by score descending, return all results (for Stage 2)
        return [r[0] for r in sorted(all_results.values(), key=lambda x: x[1], reverse=True)]

    def _fallback_search(
        self,
        cur: sqlite3.Cursor,
        doc_ids: list[str] | None,
        domain: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Fallback: return chunks from specified docs/domain when FTS yields nothing."""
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
        # Prefer chunks with tables/clauses, then by size
        sql = (
            f"SELECT * FROM chunks{where} "
            f"ORDER BY CASE WHEN chunk_type='table' THEN 0 WHEN chunk_type='clause' THEN 1 ELSE 2 END, "
            f"token_estimate DESC LIMIT ?"
        )
        params.append(limit)

        results: list[dict[str, Any]] = []
        for chunk in cur.execute(sql, params).fetchall():
            results.append(self._row_to_chunk(chunk, 0))
        return results

    # ------------------------------------------------------------------
    # Multi-path retrieval (Stage 1)
    # ------------------------------------------------------------------

    def multi_path_search(
        self,
        query_plan: QueryPlan,
        top_k: int = 30,
    ) -> dict[str, list[dict[str, Any]]]:
        """Execute all retrieval paths for broad recall.

        Returns per-path results for RRF fusion.
        """
        weights = get_domain_search_weights(query_plan.domain)
        doc_ids = query_plan.doc_ids if query_plan.doc_ids else None

        results: dict[str, list[dict[str, Any]]] = {}

        # Path 1: FTS5 (always, broad recall)
        results["fts"] = self._fts_search(
            query_plan.main_query, doc_ids, query_plan.domain, top_k,
            expand_query=True,
        )

        # Path 2: Clause index
        if query_plan.clause_refs and weights.get("clause", 0) > 0:
            clause_results = search_clauses(
                self.db_path,
                clause_nums=query_plan.clause_refs[:10],
                doc_ids=doc_ids,
                limit=top_k,
            )
            results["clause"] = [
                self._clause_to_chunk(c) for c in clause_results if c
            ]
        else:
            results["clause"] = []

        # Path 3: Table index
        if query_plan.metrics and weights.get("table", 0) > 0:
            table_results = search_tables(
                self.db_path,
                keywords=query_plan.main_query,
                metrics=query_plan.metrics,
                doc_ids=doc_ids,
                limit=top_k,
            )
            results["table"] = [
                self._table_to_chunk(t) for t in table_results if t
            ]
        else:
            results["table"] = []

        # Path 4: Entity index
        if query_plan.entities and weights.get("entity", 0) > 0:
            entity_results = search_entities(
                self.db_path,
                entity_names=query_plan.entities[:10],
                doc_ids=doc_ids,
                limit=top_k,
            )
            results["entity"] = entity_results
        else:
            results["entity"] = []

        return results

    # ------------------------------------------------------------------
    # Main entry point: Two-Stage Retrieval
    # ------------------------------------------------------------------

    def retrieve_for_question(
        self,
        q: QuestionRecord,
        query_plan: QueryPlan | None = None,
        top_k: int = 30,
        qwen_client: Any = None,
    ) -> dict[str, Any]:
        """Two-stage retrieval for a question.

        Stage 1: BM25/FTS5 broad recall (multi-path, top_k=30)
        Stage 2: Qwen relevance reranking (top-12 after scoring)

        Args:
            q: Question record.
            query_plan: Pre-computed query plan (or None to auto-generate).
            top_k: Broad recall count (default 30).
            qwen_client: QwenClient for Stage 2 scoring.

        Returns:
            {
                "qid": str,
                "evidence_by_option": {letter: [chunks]},
                "merged": [top-12 ranked chunks],
                "stage1_count": int (candidates after BM25),
                "stage2_stats": dict (reranking stats)
            }
        """
        if query_plan is None:
            from agent.retrieval.question_parser import parse_question
            query_plan = parse_question(q)

        weights = get_domain_search_weights(query_plan.domain)

        # ================================================================
        # Stage 1: BM25 Broad Recall
        # ================================================================
        path_results = self.multi_path_search(query_plan, top_k)

        # Option-specific FTS5 retrieval
        evidence_by_option: dict[str, list[dict[str, Any]]] = {}
        seen_ids: set[str] = set()
        candidate_pool: list[dict[str, Any]] = []

        for letter, option_text in q.options.items():
            opt_query = f"{q.question} {option_text}"
            opt_results = self._fts_search(
                opt_query, doc_ids=q.doc_ids, domain=q.domain, limit=top_k,
                expand_query=True,
            )
            evidence_by_option[letter] = opt_results
            for item in opt_results:
                cid = item.get("chunk_id", "")
                if cid and cid not in seen_ids:
                    seen_ids.add(cid)
                    item["_option_source"] = letter
                    candidate_pool.append(item)

        # RRF fusion for multi-path results
        rrf_merged = _rrf_fusion(path_results, weights)
        for item in rrf_merged:
            cid = item.get("chunk_id", "")
            if cid and cid not in seen_ids:
                seen_ids.add(cid)
                candidate_pool.append(item)

        # Sort by BM25 score
        candidate_pool.sort(
            key=lambda x: x.get("score", x.get("_rrf_score", 0)),
            reverse=True,
        )

        # Context expansion for top small fragments
        candidate_pool = self._expand_context(candidate_pool, top_k)

        stage1_count = len(candidate_pool)

        # ================================================================
        # Stage 2: Qwen Relevance Reranking
        # ================================================================
        if qwen_client and qwen_client.available() and candidate_pool:
            rerank_result = rerank_with_qwen(
                question=q.question,
                options=q.options,
                chunks=candidate_pool,
                qwen_client=qwen_client,
                batch_size=10,
                top_k=12,
            )
            merged = rerank_result["ranked"]
            stage2_stats = rerank_result["stats"]

            # Update evidence_by_option with coverage info
            coverage = rerank_result.get("coverage", {})
            for letter, covered_ids in coverage.items():
                # Ensure option-specific chunks are tracked
                for chunk in merged:
                    cid = chunk.get("chunk_id", "")
                    if cid in covered_ids:
                        existing = evidence_by_option.get(letter, [])
                        if not any(c.get("chunk_id") == cid for c in existing):
                            evidence_by_option.setdefault(letter, []).append(chunk)

            # Rebuild evidence_by_option from reranked results
            # The raw BM25 option assignments are stale after reranking
            reranked_evidence: dict[str, list[dict[str, Any]]] = {k: [] for k in q.options}
            for chunk in merged:
                text = chunk.get("text", "")
                for letter, opt_text in q.options.items():
                    from agent.retrieval.qwen_reranker import _option_text_overlap
                    if _option_text_overlap(text, opt_text) >= 0.25:
                        cid = chunk.get("chunk_id", "")
                        if not any(c.get("chunk_id") == cid for c in reranked_evidence[letter]):
                            reranked_evidence[letter].append(chunk)
            # Fall back to BM25 evidence for options with no reranked matches
            for letter in q.options:
                if not reranked_evidence.get(letter) and evidence_by_option.get(letter):
                    reranked_evidence[letter] = evidence_by_option[letter][:3]
            evidence_by_option = reranked_evidence
        else:
            # No Qwen available — use BM25 results directly (top-12)
            merged = candidate_pool[:12]
            stage2_stats = {"num_scored": 0, "avg_score": 0, "num_api_calls": 0, "fallback": True}

        # ================================================================
        # Coverage check & gap filling
        # ================================================================
        merged, evidence_by_option = self._fill_gaps(
            merged, evidence_by_option, q, query_plan, top_k
        )

        # Fallback: nothing found
        if not merged:
            merged = self._fts_search(
                q.question, doc_ids=q.doc_ids, domain=q.domain, limit=top_k * 2,
                expand_query=True,
            )

        return {
            "qid": q.qid,
            "evidence_by_option": evidence_by_option,
            "path_results": path_results,
            "merged": merged[: top_k],
            "stage1_count": stage1_count,
            "stage2_stats": stage2_stats,
        }

    def _fill_gaps(
        self,
        merged: list[dict[str, Any]],
        evidence_by_option: dict[str, list[dict[str, Any]]],
        q: QuestionRecord,
        query_plan: QueryPlan,
        top_k: int,
    ) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """Check per-option coverage and fill gaps with targeted re-retrieval.

        If an option has < 2 relevant chunks, run a broader search for it.
        """
        # Count chunks per option
        option_counts: dict[str, int] = {k: 0 for k in q.options}
        for chunk in merged:
            src = chunk.get("_option_source", "")
            if src in option_counts:
                option_counts[src] += 1

        # Find options with insufficient coverage
        gap_options = [k for k, v in option_counts.items() if v < 2]

        if not gap_options:
            return merged, evidence_by_option

        seen_ids = {c.get("chunk_id", "") for c in merged}

        for letter in gap_options:
            # Broader search: keep domain filter, loosen doc_id only
            gap_query = f"{q.question} {q.options.get(letter, '')}"
            gap_results = self._fts_search(
                gap_query, doc_ids=None, domain=q.domain, limit=8,
                expand_query=True,
            )
            # Extract keywords from option text for quality filtering
            from agent.text_utils import tokenize
            opt_keywords = set(tokenize(q.options.get(letter, "")))
            added = 0
            max_add = 3  # Per-option max
            for chunk in gap_results:
                if added >= max_add:
                    break
                cid = chunk.get("chunk_id", "")
                if cid not in seen_ids:
                    # Quality check: must have at least 1 keyword from option text
                    chunk_text = chunk.get("text", "")
                    if opt_keywords and not any(kw in chunk_text for kw in opt_keywords):
                        continue  # Skip irrelevant gap fill results
                    seen_ids.add(cid)
                    chunk["_option_source"] = letter
                    chunk["_source_path"] = "gap_fill"
                    merged.append(chunk)
                    evidence_by_option.setdefault(letter, []).append(chunk)
                    added += 1

        return merged, evidence_by_option

    # ------------------------------------------------------------------
    # Context expansion
    # ------------------------------------------------------------------

    def _expand_context(
        self,
        chunks: list[dict[str, Any]],
        top_k: int = 30,
    ) -> list[dict[str, Any]]:
        """Fetch adjacent chunks for top-ranked small fragments."""
        if not chunks:
            return chunks

        small_fragments = []
        for i, c in enumerate(chunks[:top_k]):
            text_len = len(c.get("text", ""))
            ctype = c.get("chunk_type", "paragraph")
            if text_len < 300 or ctype in ("clause", "table"):
                small_fragments.append(c)

        if not small_fragments:
            return chunks

        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        cur = con.cursor()

        existing_ids = {c.get("chunk_id", "") for c in chunks}
        context_chunks: list[dict[str, Any]] = []

        for frag in small_fragments[:5]:
            doc_id = frag.get("doc_id", "")
            pages = frag.get("pages", [])
            if not doc_id or not pages:
                continue

            page = pages[0] if isinstance(pages, list) else pages

            try:
                rows = cur.execute(
                    """SELECT * FROM chunks
                       WHERE doc_id = ? AND pages LIKE ?
                       ORDER BY chunk_id LIMIT 8""",
                    (doc_id, f"%{page}%"),
                ).fetchall()

                for offset in (-1, 1):
                    adj_page = page + offset
                    adj_rows = cur.execute(
                        """SELECT * FROM chunks
                           WHERE doc_id = ? AND pages LIKE ?
                           ORDER BY chunk_id LIMIT 4""",
                        (doc_id, f"%{adj_page}%"),
                    ).fetchall()
                    rows = list(rows) + list(adj_rows)
            except sqlite3.OperationalError:
                rows = []

            for row in rows:
                cid = row["chunk_id"]
                if cid not in existing_ids:
                    existing_ids.add(cid)
                    chunk = self._row_to_chunk(row, 0.5)
                    chunk["_source_path"] = "context_expand"
                    context_chunks.append(chunk)

        con.close()

        return chunks + context_chunks

    # ------------------------------------------------------------------
    # Iterative retrieval (kept for backward compat)
    # ------------------------------------------------------------------

    def retrieve_iterative(
        self,
        q: QuestionRecord,
        query_plan: QueryPlan | None = None,
        top_k: int = 30,
        max_iterations: int = 2,
        coverage_threshold: float = 0.5,
        qwen_client: Any = None,
    ) -> dict[str, Any]:
        """Iterative retrieval with gap filling (up to 2 rounds)."""
        if query_plan is None:
            from agent.retrieval.question_parser import parse_question
            query_plan = parse_question(q)

        # Round 1: Standard two-stage retrieval
        result = self.retrieve_for_question(q, query_plan, top_k, qwen_client)
        merged = result["merged"]

        # Round 2: Additional gap filling if coverage is low
        if max_iterations > 1:
            option_coverage = {k: 0 for k in q.options}
            for chunk in merged:
                src = chunk.get("_option_source", "")
                if src in option_coverage:
                    option_coverage[src] += 1

            insufficient = sum(1 for v in option_coverage.values() if v < 2)
            if insufficient > 0:
                # Broader search without doc_id filter
                broad_results = self._fts_search(
                    q.question, doc_ids=None, domain=q.domain, limit=top_k,
                    expand_query=True,
                )
                seen_ids = {c.get("chunk_id", "") for c in merged}
                added = 0
                for chunk in broad_results:
                    if added >= 8:
                        break
                    cid = chunk.get("chunk_id", "")
                    if cid not in seen_ids:
                        seen_ids.add(cid)
                        chunk["_source_path"] = "iter2_broad"
                        merged.append(chunk)
                        added += 1

                result["merged"] = merged
                result["iterations"] = 2

        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_chunk(row: Any, score: float) -> dict[str, Any]:
        """Convert an sqlite3.Row to a dict-compatible chunk."""
        row_keys = set(row.keys())
        pages_raw = row["pages"] if "pages" in row_keys else "[]"
        if isinstance(pages_raw, str):
            try:
                pages = json.loads(pages_raw)
            except json.JSONDecodeError:
                pages = []
        else:
            pages = pages_raw

        heading_raw = row["heading_path"] if "heading_path" in row_keys else "[]"
        if isinstance(heading_raw, str):
            try:
                heading_path = json.loads(heading_raw)
            except json.JSONDecodeError:
                heading_path = []
        else:
            heading_path = heading_raw

        source_path = row["source_path"] if "source_path" in row_keys else ""
        chunk_type = row["chunk_type"] if "chunk_type" in row_keys else "paragraph"

        return {
            "chunk_id": row["chunk_id"],
            "doc_id": row["doc_id"],
            "domain": row["domain"] if "domain" in row_keys else "",
            "pages": pages,
            "heading_path": heading_path,
            "text": row["text"],
            "score": score,
            "source_path": source_path,
            "chunk_type": chunk_type,
        }

    @staticmethod
    def _clause_to_chunk(clause: dict[str, Any]) -> dict[str, Any]:
        return {
            "chunk_id": clause.get("clause_id", ""),
            "doc_id": clause.get("doc_id", ""),
            "domain": "",
            "pages": [clause.get("page", 0)],
            "heading_path": [],
            "text": clause.get("clause_text", ""),
            "score": 1.0,
            "source_path": "",
            "chunk_type": "clause",
        }

    @staticmethod
    def _table_to_chunk(table: dict[str, Any]) -> dict[str, Any]:
        return {
            "chunk_id": table.get("table_id", ""),
            "doc_id": table.get("doc_id", ""),
            "domain": "",
            "pages": [table.get("page", 0)],
            "heading_path": [],
            "text": table.get("markdown", table.get("caption", "")),
            "score": 0.8,
            "source_path": table.get("source_path", ""),
            "chunk_type": "table",
        }
