"""Document ingestion and structure-preserving parsing primitives."""

from backend.app.document.models import (
    DocumentChunk,
    DocumentManifest,
    DocumentPage,
    ParseResult,
    TableBlock,
    TableCell,
)
from backend.app.document.layout_schema import (
    LayoutBBox,
    LayoutBlock,
    LayoutDocument,
    LayoutPage,
    LayoutParseConfig,
    OCRPageResult,
    OCRWord,
    TableSpanRef,
)
from backend.app.document.ocr import CallableOCRAdapter, OCRAdapter, UnavailableOCRAdapter
from backend.app.document.parser import DocumentParser
from backend.app.document.pdf_ingest import (
    DocumentParseError,
    PdfIngestor,
    PdfLayoutIngestor,
    parse_pdf_bytes,
    parse_pdf_path,
)
from backend.app.document.store import DocumentStore
from backend.app.document.evidence_locator import EvidenceLocator, EvidenceLookup, EvidenceLocatorService
from backend.app.document.progress import PHASES, ProgressSnapshot, ProgressStore, ProgressTransitionError

__all__ = [
    "DocumentChunk",
    "DocumentManifest",
    "DocumentPage",
    "ParseResult",
    "TableBlock",
    "TableCell",
    "DocumentParser",
    "DocumentStore",
    "EvidenceLocator",
    "EvidenceLookup",
    "EvidenceLocatorService",
    "PHASES",
    "ProgressSnapshot",
    "ProgressStore",
    "ProgressTransitionError",
    "LayoutBBox",
    "LayoutBlock",
    "LayoutDocument",
    "LayoutPage",
    "LayoutParseConfig",
    "OCRAdapter",
    "OCRPageResult",
    "OCRWord",
    "TableSpanRef",
    "CallableOCRAdapter",
    "UnavailableOCRAdapter",
    "DocumentParseError",
    "PdfIngestor",
    "PdfLayoutIngestor",
    "parse_pdf_bytes",
    "parse_pdf_path",
]
