"""PDF layout ingestion with optional OCR and soft-failure semantics."""
from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path
from typing import Any

from .layout_schema import DocumentParseError, LayoutBlock, LayoutDocument, LayoutPage, LayoutParseConfig
from .ocr import OCRAdapter, coerce_ocr_result


def _stable_id(*parts: object) -> str:
    return hashlib.sha1("|".join(str(part) for part in parts).encode("utf-8", errors="ignore")).hexdigest()[:20]


def _block_from_tuple(doc_id: str, page: int, index: int, item: tuple[Any, ...]) -> LayoutBlock | None:
    if len(item) < 5:
        return None
    text = str(item[4] or "").strip()
    if not text:
        return None
    bbox = [float(value) for value in item[:4]]
    return LayoutBlock(block_id=f"{doc_id}:p{page}:b{index}", kind="text", text=text, bbox=bbox, source="embedded_text")


class PdfLayoutIngestor:
    def __init__(self, *, config: LayoutParseConfig | None = None, ocr_adapter: OCRAdapter | Any | None = None, ocr_provider: Any | None = None, enable_ocr: bool | None = None) -> None:
        self.config = config or LayoutParseConfig()
        self.ocr_adapter = ocr_adapter or ocr_provider
        if enable_ocr is not None:
            self.config = self.config.model_copy(update={"enable_ocr": bool(enable_ocr)})

    def ingest_bytes(self, raw: bytes, *, filename: str = "document.pdf", doc_id: str | None = None, **kwargs: Any) -> LayoutDocument:
        if not raw:
            raise DocumentParseError("document bytes are empty")
        try:
            import fitz  # type: ignore
        except Exception as exc:
            raise DocumentParseError("PyMuPDF is required for PDF ingestion") from exc
        digest = hashlib.sha256(raw).hexdigest()
        identifier = doc_id or f"doc_{digest[:16]}"
        if not filename.lower().endswith(".pdf"):
            raise DocumentParseError("PdfLayoutIngestor accepts PDF input only")
        try:
            pdf = fitz.open(stream=raw, filetype="pdf")
        except Exception as exc:
            raise DocumentParseError(f"unable to open PDF: {type(exc).__name__}") from exc
        warnings: list[str] = []
        pages: list[LayoutPage] = []
        try:
            total = len(pdf)
            if total == 0:
                raise DocumentParseError("PDF has no pages")
            if total > self.config.max_pages:
                warnings.append(f"max_pages_exceeded:{total}>{self.config.max_pages}")
            for page_number, page in enumerate(pdf, start=1):
                if page_number > self.config.max_pages:
                    break
                page_warnings: list[str] = []
                width, height = float(page.rect.width), float(page.rect.height)
                embedded_blocks: list[LayoutBlock] = []
                try:
                    raw_blocks = page.get_text("blocks", sort=True)
                except Exception as exc:
                    raw_blocks = []
                    page_warnings.append(f"text_extract_failed:{type(exc).__name__}")
                for index, item in enumerate(raw_blocks):
                    block = _block_from_tuple(identifier, page_number, index, item)
                    if block:
                        embedded_blocks.append(block)
                embedded_text = "\n".join(block.text for block in embedded_blocks).strip()
                text_source = "embedded_text" if embedded_text else "empty"
                blocks = embedded_blocks
                ocr_confidence = None
                if self.config.enable_ocr and (not embedded_text or len(embedded_text) < 24):
                    if self.ocr_adapter is None:
                        page_warnings.append("ocr_unavailable:adapter_not_configured")
                    else:
                        try:
                            extract = getattr(self.ocr_adapter, "extract_page", None) or getattr(self.ocr_adapter, "extract")
                            result = coerce_ocr_result(extract(page, page_number=page_number, language=self.config.ocr_language, dpi=self.config.ocr_dpi), engine=getattr(self.ocr_adapter, "engine", "unknown"), version=getattr(self.ocr_adapter, "version", "unknown"))
                            if result.text.strip():
                                ocr_blocks = [block.model_copy(update={"block_id": f"{identifier}:p{page_number}:ocr{index}"}) for index, block in enumerate(result.blocks)]
                                if not ocr_blocks:
                                    ocr_blocks = [LayoutBlock(block_id=f"{identifier}:p{page_number}:ocr0", kind="ocr_text", text=result.text.strip(), source="ocr", confidence=result.confidence)]
                                blocks = embedded_blocks + ocr_blocks if embedded_text else ocr_blocks
                                embedded_text = (embedded_text + "\n" + result.text).strip() if embedded_text else result.text.strip()
                                text_source = "mixed" if embedded_blocks else "ocr"
                                ocr_confidence = result.confidence
                            else:
                                page_warnings.append("ocr_empty_result")
                        except Exception as exc:
                            page_warnings.append(f"ocr_failed:{type(exc).__name__}:{exc}")
                page_id = f"{identifier}:p{page_number}:{_stable_id(identifier, page_number, self.config.parser_version)}"
                pages.append(LayoutPage(page=page_number, page_id=page_id, width=width, height=height, rotation=int(getattr(page, "rotation", 0) or 0), text=embedded_text, text_source=text_source, ocr_confidence=ocr_confidence, blocks=blocks, warnings=page_warnings))
                warnings.extend(f"page_{page_number}:{warning}" for warning in page_warnings)
        finally:
            pdf.close()
        return LayoutDocument(doc_id=identifier, filename=filename, content_hash=digest, parser_version=self.config.parser_version, pages=pages, warnings=warnings, page_count=len(pages))

    def parse_bytes(self, raw: bytes, **kwargs: Any) -> LayoutDocument:
        return self.ingest_bytes(raw, **kwargs)

    ingest = parse = ingest_bytes

    def ingest_path(self, path: str | Path, **kwargs: Any) -> LayoutDocument:
        file_path = Path(path).expanduser().resolve()
        try:
            raw = file_path.read_bytes()
        except OSError as exc:
            raise DocumentParseError(f"unable to read document: {file_path}") from exc
        return self.ingest_bytes(raw, filename=file_path.name, source_path=str(file_path), **kwargs)


PdfIngestor = PdfLayoutIngestor
DocumentLayoutIngestor = PdfLayoutIngestor
DocumentPdfIngestor = PdfLayoutIngestor


def parse_pdf_bytes(raw: bytes | None = None, *, data: bytes | None = None, pdf_bytes: bytes | None = None, filename: str = "document.pdf", doc_id: str | None = None, config: LayoutParseConfig | None = None, enable_ocr: bool | None = None, ocr_adapter: Any | None = None, ocr_provider: Any | None = None, **kwargs: Any) -> LayoutDocument:
    payload = raw if raw is not None else data if data is not None else pdf_bytes
    if payload is None:
        raise DocumentParseError("PDF bytes are required")
    return PdfLayoutIngestor(config=config, ocr_adapter=ocr_adapter, ocr_provider=ocr_provider, enable_ocr=enable_ocr).ingest_bytes(payload, filename=filename, doc_id=doc_id, **kwargs)


def ingest_pdf_bytes(*args: Any, **kwargs: Any) -> LayoutDocument:
    return parse_pdf_bytes(*args, **kwargs)


def parse_pdf_path(path: str | Path, *, config: LayoutParseConfig | None = None, **kwargs: Any) -> LayoutDocument:
    return PdfLayoutIngestor(config=config, ocr_adapter=kwargs.pop("ocr_adapter", None), enable_ocr=kwargs.pop("enable_ocr", None)).ingest_path(path, **kwargs)
