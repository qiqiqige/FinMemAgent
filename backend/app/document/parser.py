from __future__ import annotations

"""Deterministic document parser with optional PyMuPDF support.

The parser deliberately performs layout and structure recovery only. It does not
create semantic summaries, embeddings, rerank results, or answer questions. This
keeps the online reasoning boundary explicit and makes each evidence location
replayable from the original bytes.
"""

import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Iterable

from backend.app.document.models import (
    BoundingBox,
    DocumentChunk,
    DocumentManifest,
    DocumentPage,
    ParseResult,
    TableBlock,
    TableCell,
)
from backend.app.memory.budget import estimate_tokens


_SECTION_RE = re.compile(r"^(第[一二三四五六七八九十百千万0-9]+[章节条]|[0-9]+(?:\.[0-9]+)*\s+.+|[一二三四五六七八九十]+、.+)$")
_UNIT_RE = re.compile(r"(?:单位|计量单位)\s*[:：]\s*([^\s，,。；;]+)")
_TABLE_SEPARATOR_RE = re.compile(r"\s*\|\s*|\t+| {2,}")


def _guess_media_type(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _stable_id(*parts: object) -> str:
    raw = "|".join(str(part) for part in parts).encode("utf-8", errors="ignore")
    return hashlib.sha1(raw).hexdigest()[:20]


def _lines_to_table(doc_id: str, page: int, lines: list[str], title: str = "") -> TableBlock | None:
    candidates = [line.strip() for line in lines if line.strip()]
    if len(candidates) < 2:
        return None
    split_rows = [re.split(_TABLE_SEPARATOR_RE, line) for line in candidates]
    split_rows = [[part.strip() for part in row if part.strip()] for row in split_rows]
    width = max((len(row) for row in split_rows), default=0)
    if width < 2 or sum(len(row) >= 2 for row in split_rows) < 2:
        return None
    table_id = f"tbl_{_stable_id(doc_id, page, title, candidates[:2])}"
    unit_match = _UNIT_RE.search(title) or _UNIT_RE.search(candidates[0])
    unit = unit_match.group(1) if unit_match else None
    headers = split_rows[0]
    cells: list[TableCell] = []
    for row_number, row in enumerate(split_rows):
        for column, value in enumerate(row):
            cells.append(TableCell(row=row_number, column=column, value=value, header=row_number == 0))
    return TableBlock(
        table_id=table_id,
        doc_id=doc_id,
        start_page=page,
        end_page=page,
        title=title,
        unit=unit,
        headers=headers,
        cells=cells,
    )


class DocumentParser:
    def __init__(self, parent_chars: int = 2400, child_chars: int = 600) -> None:
        if parent_chars <= child_chars:
            raise ValueError("parent_chars must be greater than child_chars")
        self.parent_chars = parent_chars
        self.child_chars = child_chars

    def parse_path(
        self,
        path: str | Path,
        *,
        doc_id: str | None = None,
        domain: str | None = None,
        version: str | None = None,
    ) -> ParseResult:
        file_path = Path(path).expanduser().resolve()
        raw = file_path.read_bytes()
        return self.parse_bytes(
            raw,
            filename=file_path.name,
            doc_id=doc_id,
            domain=domain,
            version=version,
            source_path=str(file_path),
        )

    def parse_bytes(
        self,
        raw: bytes,
        *,
        filename: str,
        doc_id: str | None = None,
        domain: str | None = None,
        version: str | None = None,
        source_path: str | None = None,
    ) -> ParseResult:
        content_hash = hashlib.sha256(raw).hexdigest()
        identifier = doc_id or f"doc_{content_hash[:16]}"
        suffix = Path(filename).suffix.lower()
        page_texts, coordinates, warnings = self._extract_pages(raw, suffix)
        pages: list[DocumentPage] = []
        tables: list[TableBlock] = []
        for page_number, text in enumerate(page_texts, start=1):
            section = self._section_for_page(text)
            page_tables = self._extract_tables(identifier, page_number, text)
            tables.extend(page_tables)
            pages.append(
                DocumentPage(
                    doc_id=identifier,
                    page=page_number,
                    text=text,
                    section=section,
                    tables=[table.table_id for table in page_tables],
                    coordinates=coordinates[page_number - 1] if page_number - 1 < len(coordinates) else [],
                )
            )
        manifest = DocumentManifest(
            doc_id=identifier,
            filename=filename,
            content_hash=content_hash,
            media_type=_guess_media_type(Path(filename)),
            title=Path(filename).stem,
            domain=domain,
            version=version,
            page_count=len(pages),
            source_path=source_path,
        )
        chunks = self._build_chunks(manifest, pages, tables)
        return ParseResult(manifest=manifest, pages=pages, tables=tables, chunks=chunks, warnings=warnings)

    def _extract_pages(self, raw: bytes, suffix: str) -> tuple[list[str], list[list[BoundingBox]], list[str]]:
        warnings: list[str] = []
        if suffix == ".pdf":
            try:
                import fitz  # type: ignore

                pdf = fitz.open(stream=raw, filetype="pdf")
                pages: list[str] = []
                boxes: list[list[BoundingBox]] = []
                for page in pdf:
                    pages.append(page.get_text("text", sort=True).strip())
                    blocks = page.get_text("blocks", sort=True)
                    boxes.append([BoundingBox(x0=b[0], y0=b[1], x1=b[2], y1=b[3]) for b in blocks])
                return pages or [""], boxes, warnings
            except Exception as exc:  # pragma: no cover - depends on optional PDF parser
                warnings.append(f"pdf_parse_fallback:{type(exc).__name__}")
        text = raw.decode("utf-8", errors="replace")
        # HTML is accepted as a deterministic text source without executing markup.
        if suffix in {".html", ".htm"}:
            try:
                from bs4 import BeautifulSoup  # type: ignore

                text = BeautifulSoup(text, "html.parser").get_text("\n")
            except Exception:
                text = re.sub(r"<[^>]+>", " ", text)
        pages = [part.strip() for part in re.split(r"\f|\n\s*---\s*page\s+\d+\s*---\s*\n", text, flags=re.I)]
        return pages or [""], [[] for _ in pages], warnings

    @staticmethod
    def _section_for_page(text: str) -> str:
        for line in text.splitlines():
            normalized = " ".join(line.split())
            if normalized and _SECTION_RE.match(normalized):
                return normalized[:200]
        return ""

    @staticmethod
    def _extract_tables(doc_id: str, page: int, text: str) -> list[TableBlock]:
        lines = text.splitlines()
        tables: list[TableBlock] = []
        current: list[str] = []
        title = ""
        for line in lines + [""]:
            is_row = bool(re.search(r"\||\t| {2,}", line.strip()))
            if is_row:
                current.append(line)
                continue
            if current:
                table = _lines_to_table(doc_id, page, current, title)
                if table:
                    tables.append(table)
                current = []
            if line.strip():
                title = line.strip()[:200]
        return tables

    def _build_chunks(
        self,
        manifest: DocumentManifest,
        pages: Iterable[DocumentPage],
        tables: Iterable[TableBlock],
    ) -> list[DocumentChunk]:
        chunks: list[DocumentChunk] = []
        for page in pages:
            text = page.text.strip()
            if not text:
                continue
            parent_id = f"{manifest.doc_id}:p{page.page}:parent"
            chunks.append(
                DocumentChunk(
                    evidence_id=parent_id,
                    doc_id=manifest.doc_id,
                    page=page.page,
                    text=text,
                    kind="parent",
                    section=page.section,
                    token_count=estimate_tokens(text),
                    support_score=0.5,
                )
            )
            for offset in range(0, len(text), self.child_chars):
                child_text = text[offset : offset + self.child_chars]
                child_id = f"{manifest.doc_id}:p{page.page}:c{offset // self.child_chars}"
                chunks.append(
                    DocumentChunk(
                        evidence_id=child_id,
                        doc_id=manifest.doc_id,
                        page=page.page,
                        text=child_text,
                        kind="child",
                        parent_id=parent_id,
                        section=page.section,
                        token_count=estimate_tokens(child_text),
                        support_score=0.55,
                    )
                )
        for table in tables:
            text = table.to_text()
            chunks.append(
                DocumentChunk(
                    evidence_id=f"{table.doc_id}:{table.table_id}",
                    doc_id=table.doc_id,
                    page=table.start_page,
                    text=text,
                    kind="table",
                    table_id=table.table_id,
                    token_count=estimate_tokens(text),
                    support_score=0.75,
                    metadata={"end_page": table.end_page, "unit": table.unit, "headers": table.headers},
                )
            )
        return chunks
