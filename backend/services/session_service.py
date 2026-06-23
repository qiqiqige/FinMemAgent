"""Session management service — conversation history and memory persistence."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SessionService:
    """Manages conversation sessions with history and memory persistence.

    Each session stores:
    - Conversation history (qid, question, answer, confidence, timestamp)
    - Token usage statistics
    - Session metadata
    """

    def __init__(self, storage_dir: str = "sessions"):
        self._storage_dir = Path(storage_dir)
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        self._sessions: dict[str, dict[str, Any]] = {}

    def create_session(self, name: str = "") -> str:
        """Create a new conversation session.

        Returns:
            session_id string.
        """
        session_id = str(uuid.uuid4())[:8]
        now = datetime.now(timezone.utc).isoformat()

        self._sessions[session_id] = {
            "session_id": session_id,
            "name": name or f"Session {session_id}",
            "created_at": now,
            "updated_at": now,
            "conversations": [],
            "token_usage": {"prompt": 0, "completion": 0, "total": 0},
            "documents_loaded": [],
            "memory_snapshot": {},
        }

        self._save(session_id)
        return session_id

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        """Get session by ID."""
        if session_id in self._sessions:
            return dict(self._sessions[session_id])

        # Try loading from disk
        session = self._load(session_id)
        if session:
            self._sessions[session_id] = session
            return dict(session)

        return None

    def add_conversation(
        self,
        session_id: str,
        question: str,
        answer_data: dict[str, Any],
    ) -> None:
        """Add a conversation turn to a session."""
        session = self._sessions.get(session_id)
        if not session:
            session = self._load(session_id)
            if not session:
                return
            self._sessions[session_id] = session

        conv = {
            "qid": answer_data.get("qid", ""),
            "question": question,
            "answer": answer_data.get("answer", ""),
            "confidence": answer_data.get("confidence", 0.5),
            "mode": answer_data.get("mode", ""),
            "reasoning_chain": answer_data.get("reasoning_chain", "")[:500],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        session["conversations"].append(conv)
        session["updated_at"] = datetime.now(timezone.utc).isoformat()

        # Update token usage
        tokens = answer_data.get("total_tokens", 0)
        session["token_usage"]["total"] += tokens

        self._save(session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        """List all available sessions."""
        sessions = []

        # In-memory sessions
        for sid, s in self._sessions.items():
            sessions.append(self._session_summary(s))

        # On-disk sessions not yet loaded
        for f in self._storage_dir.glob("*.json"):
            sid = f.stem
            if sid not in self._sessions:
                try:
                    s = json.loads(f.read_text(encoding="utf-8"))
                    sessions.append(self._session_summary(s))
                except Exception:
                    pass

        sessions.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        return sessions

    def delete_session(self, session_id: str) -> bool:
        """Delete a session."""
        self._sessions.pop(session_id, None)
        path = self._storage_dir / f"{session_id}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    def get_conversation_history(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Get recent conversation history for a session."""
        session = self.get_session(session_id)
        if not session:
            return []
        return session.get("conversations", [])[-limit:]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _save(self, session_id: str) -> None:
        """Save session to disk."""
        session = self._sessions.get(session_id)
        if not session:
            return
        path = self._storage_dir / f"{session_id}.json"
        path.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load(self, session_id: str) -> dict[str, Any] | None:
        """Load session from disk."""
        path = self._storage_dir / f"{session_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    @staticmethod
    def _session_summary(session: dict[str, Any]) -> dict[str, Any]:
        """Create a summary dict for a session."""
        return {
            "session_id": session.get("session_id", ""),
            "name": session.get("name", ""),
            "created_at": session.get("created_at", ""),
            "updated_at": session.get("updated_at", ""),
            "questions_answered": len(session.get("conversations", [])),
            "token_usage": session.get("token_usage", {}),
            "documents_loaded": session.get("documents_loaded", []),
        }


# Global singleton
_session_service: SessionService | None = None


def get_session_service(storage_dir: str = "sessions") -> SessionService:
    """Get or create the global session service."""
    global _session_service
    if _session_service is None:
        _session_service = SessionService(storage_dir)
    return _session_service
