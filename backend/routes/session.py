"""Session management API."""

from fastapi import APIRouter, HTTPException
from backend.services.session_service import get_session_service

router = APIRouter()


@router.get("/session/{session_id}")
async def get_session(session_id: str):
    """Get session details."""
    svc = get_session_service()
    session = svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": session["session_id"],
        "name": session.get("name", ""),
        "created_at": session.get("created_at", ""),
        "questions_answered": len(session.get("conversations", [])),
        "token_usage": session.get("token_usage", {}),
        "conversations": session.get("conversations", [])[-20:],
    }


@router.post("/session")
async def create_session(name: str = ""):
    """Create a new session."""
    svc = get_session_service()
    session_id = svc.create_session(name)
    return {"session_id": session_id}


@router.get("/sessions")
async def list_sessions():
    """List all sessions."""
    svc = get_session_service()
    return {"sessions": svc.list_sessions()}


@router.delete("/session/{session_id}")
async def delete_session(session_id: str):
    """Delete a session."""
    svc = get_session_service()
    if svc.delete_session(session_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Session not found")
