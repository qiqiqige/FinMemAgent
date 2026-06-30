from __future__ import annotations

"""Document registry — scans raw PDFs, builds document metadata."""

import json
from pathlib import Path
from typing import Any

from agent.schemas import DocMeta

# Domain inference from directory name
_DIR_DOMAIN_MAP: dict[str, str] = {
    "insurance": "insurance",
    "regulatory": "regulatory",
    "financial_contracts": "financial_contracts",
    "financial_reports": "financial_reports",
    "research": "research",
}


def scan_raw_files(base: Path, extensions: tuple[str, ...]) -> list[Path]:
    """Scan *base* for files matching *extensions* (case-insensitive + dedup).

    On case-insensitive filesystems (Windows), ``rglob("*.pdf")`` already
    matches ``.PDF``, so adding a second ``rglob("*.PDF")`` creates
    duplicates.  This helper uses a single glob per extension and deduplicates
    by absolute-path-as-posix-lowercased, which is safe on all platforms.
    """
    seen: set[str] = set()
    files: list[Path] = []
    for ext in extensions:
        for f in base.rglob(f"*{ext}"):
            key = f.resolve().as_posix().lower()
            if key not in seen:
                seen.add(key)
                files.append(f)
    return files


def _infer_domain(path: str | Path) -> str:
    """Infer domain from the parent directory name."""
    parts = Path(path).parts
    for part in parts:
        part_lower = part.lower().replace("-", "_")
        if part_lower in _DIR_DOMAIN_MAP:
            return _DIR_DOMAIN_MAP[part_lower]
    return ""


def _infer_year(name: str) -> int | None:
    """Extract year from filename (e.g. annual_byd_2025_report → 2025)."""
    import re
    m = re.search(r"(\d{4})", name)
    if m:
        y = int(m.group(1))
        if 2000 <= y <= 2030:
            return y
    return None


class DocumentRegistry:
    """Registry of all available documents."""

    def __init__(self):
        self._docs: dict[str, DocMeta] = {}

    def scan(self, raw_dir: str | Path) -> list[DocMeta]:
        """Scan raw PDF directory and register all documents."""
        raw_dir = Path(raw_dir)
        if not raw_dir.exists():
            return []

        pdf_files = scan_raw_files(raw_dir, ('.pdf',))
        docs: list[DocMeta] = []

        for pdf_path in sorted(pdf_files):
            doc_id = pdf_path.stem
            domain = _infer_domain(pdf_path)
            year = _infer_year(pdf_path.name)
            title = pdf_path.name.replace(".pdf", "").replace(".PDF", "")
            # Clean up title
            title = title.replace("_", " ").strip()

            meta = DocMeta(
                doc_id=doc_id,
                domain=domain,
                title=title,
                source_path=str(pdf_path),
                year=year,
            )
            self._docs[doc_id] = meta
            docs.append(meta)

        return docs

    def register_doc(
        self, doc_id: str, domain: str, title: str,
        source_path: str, source_type: str = "",
    ) -> None:
        """Register a single document (called from main thread after merge)."""
        self._docs[doc_id] = DocMeta(
            doc_id=doc_id, domain=domain, title=title,
            source_path=source_path,
        )

    def get(self, doc_id: str) -> DocMeta | None:
        return self._docs.get(doc_id)

    def list_by_domain(self, domain: str) -> list[DocMeta]:
        return [d for d in self._docs.values() if d.domain == domain]

    def list_all(self) -> list[DocMeta]:
        return sorted(self._docs.values(), key=lambda d: d.doc_id)

    def to_jsonl(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for d in sorted(self._docs.values(), key=lambda x: x.doc_id):
                f.write(json.dumps({
                    "doc_id": d.doc_id,
                    "domain": d.domain,
                    "title": d.title,
                    "source_path": d.source_path,
                    "year": d.year,
                    "company": d.company,
                    "product": d.product,
                }, ensure_ascii=False) + "\n")

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "DocumentRegistry":
        reg = cls()
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                reg._docs[obj["doc_id"]] = DocMeta(
                    doc_id=obj["doc_id"],
                    domain=obj.get("domain", ""),
                    title=obj.get("title", ""),
                    source_path=obj.get("source_path", ""),
                    year=obj.get("year"),
                    company=obj.get("company", ""),
                    product=obj.get("product", ""),
                )
        return reg


def load_registry(data_dir: str | Path) -> DocumentRegistry:
    """Load registry from processed_data/document_registry.jsonl."""
    reg_path = Path(data_dir) / "document_registry.jsonl"
    if reg_path.exists():
        return DocumentRegistry.from_jsonl(reg_path)
    return DocumentRegistry()
