"""Chat API — question answering endpoint."""

from fastapi import APIRouter, HTTPException
from backend.models.schemas import ChatRequest, ChatResponse
from backend.services.session_service import get_session_service

router = APIRouter()

# Lazy-initialized pipeline service
_pipeline = None


def _get_pipeline():
    global _pipeline
    if _pipeline is None:
        from backend.services.pipeline_service import PipelineService
        _pipeline = PipelineService()
    return _pipeline


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """Answer a single question.

    The question can be a plain text question (options will be parsed from text)
    or a structured question with pre-defined options.
    """
    service = _get_pipeline()
    session_svc = get_session_service()

    # Build question data from request
    question_data = {
        "qid": f"chat_{request.session_id}_{len(session_svc.get_conversation_history(request.session_id))}",
        "question": request.question,
        "domain": request.domain or "financial_reports",
        "options": request.options or _parse_options_from_text(request.question),
        "answer_format": "mcq" if not request.options or len(request.options or {}) <= 2 else "multi",
        "doc_ids": request.doc_ids or [],
        "split": "A",
    }

    try:
        result = service.answer_question(question_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline error: {e}")

    # Record conversation
    session_svc.add_conversation(request.session_id, request.question, result)

    return ChatResponse(
        qid=result["qid"],
        answer=result["answer"],
        confidence=result["confidence"],
        mode=result["mode"],
        reasoning_chain=result["reasoning_chain"],
        judgments=result["judgments"],
        evidence_ids=result["evidence_ids"],
        total_tokens=result["total_tokens"],
    )


def _parse_options_from_text(text: str) -> dict[str, str]:
    """Attempt to parse A/B/C/D options from text."""
    import re
    options = {}
    for match in re.finditer(r'([A-D])[.、:：]\s*(.+?)(?=\s*[A-D][.、:：]|\s*$)', text):
        options[match.group(1)] = match.group(2).strip()
    return options if options else {"A": text}
