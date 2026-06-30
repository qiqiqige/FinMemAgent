from __future__ import annotations

"""Concurrent document preprocessing pipeline.

Two-phase design with ThreadPoolExecutor + threading.local() per-worker
QwenClient isolation, following the same pattern as ``ConcurrentProcessor``
in ``agent/concurrency/worker_pool.py``.

**Quality guarantee**: Workers return self-contained ``FileParseResult``
objects.  All shared-list mutations happen in the main thread during the
merge step.  Zero shared mutable state during worker execution.
"""

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# FileParseResult — self-contained output of one parsed file
# ---------------------------------------------------------------------------

@dataclass
class FileParseResult:
    """Every field is populated by the worker; no references to shared state."""
    index: int
    doc_id: str
    domain: str
    file_type: str                # "pdf" | "html" | "txt"
    source_path: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    chunks: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    clauses: list[dict[str, Any]] = field(default_factory=list)
    doc_record: dict[str, Any] = field(default_factory=dict)
    parse_quality: dict[str, Any] = field(default_factory=dict)
    first_text: str = ""            # first block text for Phase 2 metadata
    error: str | None = None


# ---------------------------------------------------------------------------
# PreprocessingPipeline
# ---------------------------------------------------------------------------

class PreprocessingPipeline:
    """Concurrent document preprocessing with two-phase execution.

    Phase 1  — parse all files (PDF / HTML / TXT) concurrently.
    Phase 2  — extract metadata for all documents concurrently.

    Uses ``threading.local()`` so every OS thread gets its own ``QwenClient``
    (own HTTP connection, own response cache).  Workers never mutate shared
    state — results are returned as ``FileParseResult`` objects and merged
    in the main thread.
    """

    def __init__(
        self,
        config: dict[str, Any],
        max_workers: int = 4,
    ) -> None:
        self.config = config
        self.max_workers = max_workers
        self._thread_local = threading.local()

    # ------------------------------------------------------------------
    # Thread-local QwenClient (same pattern as ConcurrentProcessor)
    # ------------------------------------------------------------------

    def _get_qwen(self) -> Any:
        """Return a thread-local QwenClient instance."""
        if not hasattr(self._thread_local, "qwen"):
            from agent.qwen_client import QwenClient
            self._thread_local.qwen = QwenClient(self.config)
        return self._thread_local.qwen

    # ==================================================================
    # Phase 1 — parallel file parsing
    # ==================================================================

    def _parse_one_file(
        self,
        file_path: Path,
        file_type: str,
        index: int,
        *,
        html_use_qwen: bool = True,
        use_docling: bool = False,
        use_structure: bool = True,
    ) -> FileParseResult:
        """Parse a single file inside a worker thread.

        Returns a **self-contained** ``FileParseResult`` — does NOT touch
        any shared lists or dicts.
        """
        from agent.preprocessing.registry import _infer_domain
        from agent.preprocessing.parse_pdf import parse_pdf
        from agent.preprocessing.chunk_builder import build_chunks
        from agent.schemas import BlockRecord

        doc_id = file_path.stem
        domain = _infer_domain(file_path)

        try:
            # --- Parse according to type ---
            blocks: list[Any] = []
            if file_type == "pdf":
                blocks = parse_pdf(
                    file_path,
                    use_docling=use_docling,
                    use_structure=use_structure,
                )
            elif file_type == "html":
                from agent.preprocessing.parse_html import parse_html
                qwen_client = self._get_qwen() if html_use_qwen else None
                raw_blocks = parse_html(file_path, qwen_client=qwen_client)
                blocks = [
                    BlockRecord(
                        block_id=rb["block_id"], doc_id=rb["doc_id"],
                        page=rb.get("page", 1), text=rb.get("text", ""),
                        block_type=rb.get("block_type", "paragraph"),
                        heading_path=rb.get("heading_path", []),
                    ) for rb in raw_blocks
                ]
            elif file_type == "txt":
                from agent.preprocessing.parse_txt import parse_txt
                raw_blocks = parse_txt(file_path)
                blocks = [
                    BlockRecord(
                        block_id=rb["block_id"], doc_id=rb["doc_id"],
                        page=rb.get("page", 1), text=rb.get("text", ""),
                        block_type=rb.get("block_type", "paragraph"),
                        heading_path=rb.get("heading_path", []),
                    ) for rb in raw_blocks
                ]

            if not blocks:
                return FileParseResult(
                    index=index, doc_id=doc_id, domain=domain,
                    file_type=file_type, source_path=str(file_path),
                    parse_quality={"doc_id": doc_id, "status": "no_blocks"},
                )

            # --- Build block dicts ---
            block_dicts: list[dict[str, Any]] = []
            for b in blocks:
                block_dicts.append({
                    "block_id": b.block_id, "doc_id": b.doc_id,
                    "page": b.page, "text": b.text,
                    "block_type": b.block_type,
                    "heading_path": b.heading_path,
                })

            # --- Build chunks ---
            chunks = build_chunks(blocks, doc_id=doc_id, domain=domain)
            chunk_dicts: list[dict[str, Any]] = []
            for c in chunks:
                chunk_dicts.append({
                    "chunk_id": c.chunk_id, "doc_id": c.doc_id,
                    "domain": c.domain, "pages": c.pages,
                    "heading_path": c.heading_path, "text": c.text,
                    "chunk_type": c.chunk_type,
                    "token_estimate": c.token_estimate,
                })

            # --- Collect structured records ---
            table_dicts: list[dict[str, Any]] = []
            clause_dicts: list[dict[str, Any]] = []
            for b in blocks:
                bt = b.block_type
                text = b.text
                bid = b.block_id

                if bt == "table":
                    # Extract context: paragraph before and after this table
                    context_before = ""
                    context_after = ""
                    for j, bb in enumerate(blocks):
                        if bb.block_id == bid:
                            # Look backwards for nearest paragraph
                            for k in range(j - 1, -1, -1):
                                if blocks[k].block_type in ("paragraph", "clause"):
                                    ctx_text = blocks[k].text.strip()
                                    context_before = ctx_text[-300:]  # Last 300 chars
                                    break
                            # Look forwards for nearest paragraph
                            for k in range(j + 1, len(blocks)):
                                if blocks[k].block_type in ("paragraph", "clause"):
                                    ctx_text = blocks[k].text.strip()
                                    context_after = ctx_text[:300]  # First 300 chars
                                    break
                            break

                    table_dicts.append({
                        "table_id": bid,
                        "doc_id": doc_id,
                        "page": b.page,
                        "caption": (
                            getattr(b, "table_caption", f"Table (page {b.page})")
                            if hasattr(b, "table_caption") else ""
                        ),
                        "headers_json": (
                            json.dumps(getattr(b, "table_headers", []), ensure_ascii=False)
                            if hasattr(b, "table_headers") else "[]"
                        ),
                        "markdown": (
                            getattr(b, "table_md", text)
                            if hasattr(b, "table_md") else text
                        ),
                        "source_path": str(file_path),
                        "table_context_before": context_before,
                        "table_context_after": context_after,
                    })

                if bt == "clause":
                    cm = re.search(
                        r"(第\s*[零〇一二两三四五六七八九十百千万\d]+\s*条)", text,
                    )
                    clause_num = cm.group(1) if cm else ""
                    clause_dicts.append({
                        "clause_id": bid,
                        "doc_id": doc_id,
                        "clause_num": clause_num,
                        "clause_text": text,
                        "page": b.page,
                        "heading_path": json.dumps(b.heading_path, ensure_ascii=False),
                    })

            # --- Doc record ---
            doc_record = {
                "doc_id": doc_id, "domain": domain,
                "title": file_path.name, "source_path": str(file_path),
                "source_type": file_type,
                "page_count": len({b.page for b in blocks}),
                "chunk_count": len(chunks),
            }

            # --- Parse quality ---
            text_len = sum(len(b.text) for b in blocks)
            heading_count = sum(1 for b in blocks if b.block_type == "heading")
            table_count = sum(1 for b in blocks if b.block_type == "table")
            clause_count = sum(1 for b in blocks if b.block_type == "clause")

            pq = {
                "doc_id": doc_id, "blocks": len(blocks),
                "chunks": len(chunks), "total_chars": text_len,
                "headings": heading_count, "tables": table_count,
                "clauses": clause_count, "file_type": file_type,
                "status": "ok" if text_len > 100 else "low_text",
            }

            first_text = blocks[0].text if blocks else ""

            return FileParseResult(
                index=index, doc_id=doc_id, domain=domain,
                file_type=file_type, source_path=str(file_path),
                blocks=block_dicts, chunks=chunk_dicts,
                tables=table_dicts, clauses=clause_dicts,
                doc_record=doc_record, parse_quality=pq,
                first_text=first_text,
            )

        except Exception as exc:
            return FileParseResult(
                index=index, doc_id=doc_id, domain=domain,
                file_type=file_type, source_path=str(file_path),
                parse_quality={"doc_id": doc_id, "status": f"error: {exc}"},
                error=str(exc),
            )

    # ------------------------------------------------------------------
    # Phase 1 dispatcher
    # ------------------------------------------------------------------

    def process_phase1(
        self,
        file_items: list[tuple[Path, str]],
        *,
        html_use_qwen: bool = True,
        use_docling: bool = False,
        use_structure: bool = True,
    ) -> list[FileParseResult]:
        """Parse all files concurrently.

        Args:
            file_items: Ordered list of ``(path, file_type)`` tuples.

        Returns:
            Results sorted by original index — deterministic output order
            identical to the serial version.
        """
        n = len(file_items)
        results_by_index: dict[int, FileParseResult] = {}
        workers = min(self.max_workers, n) if n > 0 else 1

        from agent.utils.progress import ProgressBar
        pbar = ProgressBar(
            total=n,
            desc="  Parsing files",
            width=25,
            unit="files",
        )

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(
                    self._parse_one_file,
                    fp, ft, i,
                    html_use_qwen=html_use_qwen,
                    use_docling=use_docling,
                    use_structure=use_structure,
                ): i
                for i, (fp, ft) in enumerate(file_items)
            }

            for future in as_completed(futures):
                idx = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    fp, ft = file_items[idx]
                    from agent.preprocessing.registry import _infer_domain
                    result = FileParseResult(
                        index=idx, doc_id=fp.stem, domain=_infer_domain(fp),
                        file_type=ft, source_path=str(fp),
                        parse_quality={"doc_id": fp.stem, "status": f"error: {exc}"},
                        error=str(exc),
                    )
                results_by_index[idx] = result
                pbar.update()

        pbar.close()
        return [results_by_index[i] for i in range(n)]

    # ==================================================================
    # Phase 2 — parallel metadata extraction
    # ==================================================================

    def _extract_metadata_batch(
        self,
        doc_batch: list[tuple[str, str]],
    ) -> dict[str, dict[str, str]]:
        """Extract metadata for a batch of documents using a thread-local
        QwenClient.

        Args:
            doc_batch: List of ``(doc_id, text_sample)`` tuples.

        Returns:
            ``{doc_id: {company, product, doc_type, year}}``
        """
        from agent.preprocessing.metadata_extractor import (
            extract_year,
            extract_metadata_qwen,
            extract_metadata_rule,
        )

        qwen = self._get_qwen()
        batch_results: dict[str, dict[str, str]] = {}

        for doc_id, text_sample in doc_batch:
            year = extract_year(doc_id, text_sample)
            meta: dict[str, str] = {"company": "", "product": "", "doc_type": ""}

            if qwen.available():
                meta = extract_metadata_qwen(doc_id, text_sample, qwen)

            # Rule-based fallback if Qwen returned empty company
            if not meta.get("company"):
                rule_meta = extract_metadata_rule(text_sample)
                if rule_meta["company"]:
                    meta["company"] = rule_meta["company"]
                if not meta.get("doc_type") and rule_meta["doc_type"]:
                    meta["doc_type"] = rule_meta["doc_type"]

            batch_results[doc_id] = {
                "company": meta.get("company", ""),
                "product": meta.get("product", ""),
                "doc_type": meta.get("doc_type", ""),
                "year": str(year) if year else "",
            }

        return batch_results

    # ------------------------------------------------------------------
    # Phase 2 dispatcher
    # ------------------------------------------------------------------

    def process_phase2(
        self,
        all_docs: list[dict[str, Any]],
        all_blocks: list[dict[str, Any]],
    ) -> dict[str, dict[str, str]]:
        """Extract metadata for all documents concurrently.

        Builds ``doc_first_text`` map in the main thread (cheap CPU work),
        then distributes batches to worker threads.

        Args:
            all_docs: List of doc dicts from Phase 1 merge.
            all_blocks: List of all block dicts from Phase 1 merge.

        Returns:
            ``{doc_id: {company, product, doc_type, year}}``
        """
        # Build doc_id → first-block-text map (main thread)
        doc_first_text: dict[str, str] = {}
        for b in all_blocks:
            if b["doc_id"] not in doc_first_text:
                doc_first_text[b["doc_id"]] = b.get("text", "")

        # Prepare batches
        doc_items = [
            (d["doc_id"], doc_first_text.get(d["doc_id"], ""))
            for d in all_docs if d.get("doc_id")
        ]

        if not doc_items:
            return {}

        # Batch size: distribute evenly across workers
        batch_size = max(1, (len(doc_items) + self.max_workers - 1) // self.max_workers)
        batches = [
            doc_items[i:i + batch_size]
            for i in range(0, len(doc_items), batch_size)
        ]

        all_meta: dict[str, dict[str, str]] = {}
        workers = min(self.max_workers, len(batches))

        from agent.utils.progress import ProgressBar
        pbar = ProgressBar(
            total=len(batches),
            desc="  Extracting metadata",
            width=25,
            unit="batches",
        )

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(self._extract_metadata_batch, batch)
                for batch in batches
            ]
            for future in as_completed(futures):
                try:
                    batch_result = future.result()
                    all_meta.update(batch_result)
                except Exception:
                    pass
                pbar.update()

        pbar.close()
        return all_meta
