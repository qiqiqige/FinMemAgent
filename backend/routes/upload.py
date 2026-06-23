"""PDF upload API."""

import shutil
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

router = APIRouter()

UPLOAD_DIR = Path("uploads")


@router.post("/upload/pdf")
async def upload_pdf(file: UploadFile = File(...)):
    """Upload a PDF document for processing.

    The file is saved to uploads/ and will be processed by the indexing pipeline.
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    file_path = UPLOAD_DIR / file.filename

    try:
        with open(file_path, "wb") as f:
            shutil.copyfileobj(file.file, f)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"File save error: {e}")

    # Simple domain inference from path/filename
    domain = _infer_domain(str(file_path))
    doc_id = file_path.stem

    # Chunk count placeholder — actual processing happens during indexing
    chunks_count = _count_pages(file_path)

    return {
        "doc_id": doc_id,
        "domain": domain,
        "chunks_count": chunks_count,
        "status": "uploaded",
    }


def _infer_domain(path: str) -> str:
    """Infer domain from path keywords."""
    path_lower = path.lower()
    if "insurance" in path_lower:
        return "insurance"
    if "regulatory" in path_lower:
        return "regulatory"
    if "contract" in path_lower:
        return "financial_contracts"
    if "report" in path_lower or "annual" in path_lower:
        return "financial_reports"
    if "research" in path_lower:
        return "research"
    return "financial_reports"


def _count_pages(file_path: Path) -> int:
    """Count PDF pages (lightweight estimation)."""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(file_path))
        count = len(doc)
        doc.close()
        return count
    except Exception:
        return 0
