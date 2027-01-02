from __future__ import annotations

import os
import hashlib
import json
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

try:
    from fastapi import FastAPI, File, HTTPException, Query, Response, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.staticfiles import StaticFiles
except ImportError:  # pragma: no cover
    FastAPI = None  # type: ignore

from backend.app.agents.coordinator import MultiAgentCoordinator
from backend.app.agents.model_router import LogicalAgentRouter, ROLE_PROMPTS
from backend.app.compression.context_policy import ContextCompressor
from backend.app.document import DocumentParser, DocumentStore, EvidenceLocatorService, ProgressStore
from backend.app.graph.workflow import build_graph
from backend.app.infra.cache import RedisEvidenceCache
from backend.app.infra.checkpoint import PostgresCheckpointRuntime
from backend.app.integrations.finmemagent_bridge import FinMemAgentBridge
from backend.app.infra.status import infrastructure_status
from backend.app.model_client import OpenAICompatibleClient
from backend.app.memory.budget import estimate_tokens
from backend.app.model_health import explain_model_health
from backend.app.observability import TraceStore
from backend.app.observability.telemetry import TelemetryManager
from backend.app.retrieval.service import RetrievalService
from backend.app.retrieval.qdrant_store import QdrantEvidenceStore
from backend.app.rl.reward import compute_reward
from backend.app.sessions.store import SessionReplayError, SessionStore
from backend.app.schemas import (
    AgentInvokeRequest,
    CandidateEvidence,
    ChatRequest,
    ChatResponse,
    Citation,
    DocumentUploadResponse,
    RewardRequest,
    SessionReplayRequest,
)
from backend.app.settings import settings
from backend.app.tools.builtin import build_default_registry


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_checkpoint_runtime = PostgresCheckpointRuntime(settings.postgres_dsn) if settings.postgres_dsn else None
_checkpointer = _checkpoint_runtime.open() if _checkpoint_runtime else None
_graph = build_graph(_checkpointer)
_parser = DocumentParser()
_document_store = DocumentStore(settings.document_store_dir)
_evidence_locator = EvidenceLocatorService(_document_store)
_retrieval = RetrievalService()
_qdrant = QdrantEvidenceStore(
    url=settings.qdrant_url,
    path=settings.qdrant_path,
    collection=settings.qdrant_collection,
)
for _chunk in _document_store.chunks():
    _retrieval.add_chunks([_chunk])
_qdrant.upsert_chunks(_document_store.chunks())
_tools = build_default_registry(_retrieval)
_cache = RedisEvidenceCache(settings.redis_url, settings.redis_cache_ttl_seconds)
_model_client = OpenAICompatibleClient(
    settings.model_base_url,
    settings.model_name,
    api_key=settings.model_api_key,
    enabled=settings.enable_model_calls,
)
_model_router = LogicalAgentRouter(_model_client)
_coordinator = MultiAgentCoordinator()
_finmem_bridge = FinMemAgentBridge(
    upstream_root=Path(settings.finmemagent_root),
    index_path=Path(settings.finmem_index_path) if settings.finmem_index_path else None,
)
_telemetry = TelemetryManager.from_settings(settings)
_trace_store = TraceStore(Path("runtime/traces.jsonl"), telemetry=_telemetry)
_session_store = SessionStore(Path("runtime/sessions.jsonl"))
_progress_store = ProgressStore(Path("runtime/document-progress.jsonl"))
_compressor = ContextCompressor()


def _git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _safe_filename(filename: str) -> str:
    name = Path(filename or "document.bin").name
    return re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]", "_", name)


def _model_text(response: dict[str, Any]) -> str:
    choices = response.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message", {})
    return str(message.get("content", "") or "").strip()


def _persist_session(request: ChatRequest, response: ChatResponse) -> None:
    """Persist a redacted session summary without making chat fail on storage errors."""
    try:
        response_payload = response.model_dump(mode="json")
        request_payload = request.model_dump(mode="json")
        record = {
            "thread_id": response.thread_id,
            "title": request.query[:80].strip(),
            "status": response.status,
            "query_count": 1,
            "document_ids": list(request.doc_ids),
            "last_query": request.query,
            "last_answer": response.answer,
            "last_response": response_payload,
            "failure_code": response.warnings[0] if response.status == "failed" and response.warnings else "",
            "trace_event_count": len(response.trace),
            "quality": dict(response.quality),
        }
        _session_store.upsert(record, request_payload=request_payload)
    except Exception as exc:  # pragma: no cover - storage is best effort for chat
        _trace_store.append(response.thread_id, {"stage": "session", "detail": "session persistence failed", "error": type(exc).__name__})


def _session_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    for method_name in ("to_dict", "model_dump"):
        method = getattr(value, method_name, None)
        if callable(method):
            payload = method()
            if isinstance(payload, dict):
                return payload
    return {key: item for key, item in vars(value).items() if not key.startswith("_")}


if FastAPI is not None:
    app = FastAPI(title=settings.app_name, version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    frontend_dir = PROJECT_ROOT / "frontend"
    if frontend_dir.is_dir():
        app.mount("/ui", StaticFiles(directory=str(frontend_dir), html=True), name="ui")
    assets_dir = PROJECT_ROOT / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": settings.app_name,
            "assistant": settings.assistant_name,
            "git_commit": _git_commit(),
            "tools": len(_tools.manifest()),
            "indexed_chunks": _retrieval.index.size,
            "model_calls_enabled": settings.enable_model_calls,
        }

    @app.get("/v1/tools")
    def tool_manifest() -> dict[str, Any]:
        return {"tools": _tools.manifest()}

    @app.get("/v1/agents/manifest")
    def agent_manifest() -> dict[str, Any]:
        return {"agents": _coordinator.manifest(), "coordination": "typed_handoff_messages", "schema_version": "1.0"}

    @app.post("/v1/agents/{role}/messages")
    def logical_agent_messages(role: str, request: AgentInvokeRequest) -> dict[str, Any]:
        if role not in ROLE_PROMPTS:
            raise HTTPException(status_code=404, detail="unknown_agent_role")
        context = request.context or "\n".join(item.text for item in request.candidate_evidence)
        return {"role": role, "messages": _model_router.messages(role, request.query, context), "model": settings.model_name, "dry_run": True}

    @app.post("/v1/agents/{role}/invoke")
    def logical_agent_invoke(role: str, request: AgentInvokeRequest) -> dict[str, Any]:
        if role not in ROLE_PROMPTS:
            raise HTTPException(status_code=404, detail="unknown_agent_role")
        context = request.context or "\n".join(item.text for item in request.candidate_evidence)
        messages = _model_router.messages(role, request.query, context)
        if not settings.enable_model_calls:
            return {"role": role, "model": settings.model_name, "dry_run": True, "messages": messages}
        response = _model_router.invoke(role, request.query, context)
        return {"role": role, "model": settings.model_name, "dry_run": False, "response": response}

    @app.get("/v1/model/health")
    def model_health() -> dict[str, Any]:
        health = _model_client.health()
        health["explanation"] = explain_model_health(health)
        return health

    @app.get("/v1/infra/health")
    def infra_health() -> dict[str, Any]:
        status = infrastructure_status(settings)
        status["services"]["postgresql_checkpoint"]["runtime"] = {
            "configured": _checkpointer is not None,
            "setup": _checkpointer is not None,
        }
        status["services"]["redis_cache"]["runtime"] = _cache.health()
        status["services"]["qdrant"]["runtime"] = _qdrant.health()
        status["services"]["observability"]["runtime"] = _telemetry.health()
        return status

    @app.get("/v1/observability/health")
    def observability_health() -> dict[str, Any]:
        return _telemetry.health()

    @app.post("/v1/rl/reward")
    def rl_reward(request: RewardRequest) -> dict[str, float]:
        return {"reward": compute_reward(**request.model_dump())}

    @app.post("/v1/chat", response_model=ChatResponse)
    def chat(request: ChatRequest) -> ChatResponse:
        thread_id = request.thread_id or str(uuid.uuid4())
        trace: list[dict[str, Any]] = []
        candidate_map: dict[str, dict[str, Any]] = {}
        for item in request.candidate_evidence:
            candidate_map[item.evidence_id] = item.model_dump()
        if request.use_retrieval and _retrieval.index.size:
            cache_key = "retrieval:" + hashlib.sha256(
                json.dumps(
                    {"query": request.query, "options": request.options, "doc_ids": request.doc_ids, "top_k": request.top_k},
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()
            retrieved = _cache.get_json(cache_key)
            if retrieved is None:
                if request.options:
                    retrieved = _retrieval.search_options(request.query, request.options, doc_ids=request.doc_ids, top_k_each=max(2, request.top_k // 2))
                else:
                    retrieved = _retrieval.search(
                        request.query,
                        doc_ids=request.doc_ids,
                        top_k=request.top_k,
                        include_parents=True,
                    )
                retrieved.extend(_qdrant.search(request.query, top_k=request.top_k, doc_ids=request.doc_ids))
                _cache.set_json(cache_key, retrieved)
            else:
                trace.append({"stage": "cache", "detail": "retrieval result served from Redis", "key": cache_key})
            for item in retrieved:
                candidate_map[item["evidence_id"]] = item
            trace.append({"stage": "retrieval", "detail": "lexical evidence retrieved", "count": len(retrieved)})
        candidates = list(candidate_map.values())
        initial = {
            "thread_id": thread_id,
            "query": request.query,
            "doc_ids": request.doc_ids,
            "candidate_evidence": candidates,
            "token_budget": request.token_budget,
            "token_used": 0,
            "tool_trace": trace,
            "memory": {"navigation_only": True},
            "answer_format": request.answer_format,
            "options": request.options,
        }
        try:
            graph_config = {"configurable": {"thread_id": thread_id}} if _checkpointer else None
            result = _graph.invoke(initial, config=graph_config)
        except Exception as exc:
            _trace_store.append(thread_id, {"stage": "runtime", "detail": "graph failed", "error": type(exc).__name__})
            failed_response = ChatResponse(
                thread_id=thread_id,
                status="failed",
                answer="Agent runtime failed before producing a verified answer.",
                token_budget=request.token_budget,
                warnings=[type(exc).__name__],
            )
            _persist_session(request, failed_response)
            return failed_response
        response_trace = result.get("tool_trace", [])
        for event in response_trace:
            _trace_store.append(thread_id, event)
        answer = result.get("answer", "")
        warnings = ["真实模型调用默认关闭。设置 ENABLE_MODEL_CALLS=1 后才会调用共享 Qwen endpoint。"]
        model_call_enabled = False
        if settings.enable_model_calls and result.get("status") == "completed":
            compressed_context = result.get("compressed_context", "")
            prompt_estimate = estimate_tokens(request.query + compressed_context)
            remaining = max(0, request.token_budget - int(result.get("token_used", 0)))
            completion_cap = max(0, remaining - prompt_estimate)
            if completion_cap < 1:
                warnings.append("模型调用被硬预算门阻止，已保留经过验证的确定性答案")
            else:
                model_response = _model_router.invoke(
                    "synthesizer",
                    request.query,
                    compressed_context,
                    max_tokens=completion_cap,
                )
                generated = _model_text(model_response)
                usage = model_response.get("usage", {})
                total_model_tokens = int(usage.get("total_tokens", 0) or 0)
                result["token_used"] = int(result.get("token_used", 0)) + total_model_tokens
                if generated and int(result.get("token_used", 0)) <= request.token_budget:
                    answer = generated
                    warnings = []
                else:
                    warnings.append("模型输出未通过硬预算门，已保留经过验证的确定性答案")
                model_call_enabled = True
        if int(result.get("token_used", 0)) > request.token_budget:
            warnings.append("token budget exceeded after model call; answer remains gated by verified evidence")
        try:
            citations = [Citation.model_validate(item) for item in result.get("citations", [])]
            evidence = [CandidateEvidence.model_validate(item) for item in result.get("selected_evidence", [])]
        except Exception as exc:
            citations, evidence = [], []
            warnings.append(f"response_schema_recovery:{type(exc).__name__}")
        chat_response = ChatResponse(
            thread_id=thread_id,
            status=result.get("status", "failed"),
            answer=answer,
            citations=citations,
            evidence=evidence,
            trace=response_trace,
            token_used=int(result.get("token_used", 0)),
            token_budget=request.token_budget,
            quality=result.get("quality", {}),
            warnings=warnings,
            agent_messages=result.get("agent_messages", []),
            compression_stats=result.get("compression_stats", {}),
            route_action=result.get("route_action", ""),
            retrieval_count=len(candidates),
            model_call_enabled=model_call_enabled,
        )
        _persist_session(request, chat_response)
        return chat_response

    @app.post("/v1/documents", response_model=DocumentUploadResponse)
    async def upload_document(file: UploadFile = File(...)) -> DocumentUploadResponse:
        allowed = {".pdf", ".docx", ".xlsx", ".md", ".txt", ".html", ".htm"}
        filename = _safe_filename(file.filename or "document.bin")
        suffix = Path(filename).suffix.lower() or ".bin"
        if suffix not in allowed:
            return DocumentUploadResponse(doc_id="", filename=filename, status="rejected", error="unsupported_file_type")
        content = await file.read()
        if len(content) > settings.max_upload_mb * 1024 * 1024:
            return DocumentUploadResponse(doc_id="", filename=filename, status="rejected", error="file_too_large")
        try:
            parsed = _parser.parse_bytes(content, filename=filename)
            _progress_store.start(parsed.manifest.doc_id, total_pages=parsed.manifest.page_count)
            _progress_store.update(parsed.manifest.doc_id, "parsing", progress=0.25, processed_pages=parsed.manifest.page_count, total_pages=parsed.manifest.page_count)
            _progress_store.update(parsed.manifest.doc_id, "table_reconstruction", progress=0.5, chunk_count=len(parsed.chunks), table_count=len(parsed.tables))
            root = Path(settings.upload_dir)
            root.mkdir(parents=True, exist_ok=True)
            (root / f"{parsed.manifest.doc_id}{suffix}").write_bytes(content)
            _document_store.put(parsed)
            _retrieval.add_result(parsed)
            _progress_store.update(parsed.manifest.doc_id, "indexing_lexical", progress=0.75, chunk_count=len(parsed.chunks), table_count=len(parsed.tables), index_count=len(parsed.chunks))
            _qdrant.upsert_chunks(parsed.chunks)
            _progress_store.update(parsed.manifest.doc_id, "indexing_vector", progress=0.9, chunk_count=len(parsed.chunks), table_count=len(parsed.tables), index_count=len(parsed.chunks))
            _progress_store.update(parsed.manifest.doc_id, "completed", progress=1.0, processed_pages=parsed.manifest.page_count, chunk_count=len(parsed.chunks), table_count=len(parsed.tables), index_count=len(parsed.chunks))
            return DocumentUploadResponse(
                doc_id=parsed.manifest.doc_id,
                filename=filename,
                status="accepted",
                page_count=parsed.manifest.page_count,
                chunk_count=len(parsed.chunks),
                content_hash=parsed.manifest.content_hash,
                warnings=parsed.warnings,
            )
        except Exception as exc:
            if "parsed" in locals():
                _progress_store.fail(parsed.manifest.doc_id, type(exc).__name__, retryable=True)
            return DocumentUploadResponse(doc_id="", filename=filename, status="failed", error=type(exc).__name__)

    @app.get("/v1/documents")
    def list_documents() -> dict[str, Any]:
        return {"documents": [item.model_dump(mode="json") for item in _document_store.manifests()]}

    @app.get("/v1/documents/{doc_id}/progress")
    def document_progress(doc_id: str) -> dict[str, Any]:
        snapshot = _progress_store.get(doc_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="document_progress_not_found")
        return snapshot.to_dict()

    @app.post("/v1/documents/{doc_id}/progress/retry")
    def retry_document_progress(doc_id: str) -> dict[str, Any]:
        try:
            return _progress_store.retry(doc_id).to_dict()
        except KeyError:
            raise HTTPException(status_code=404, detail="document_progress_not_found") from None

    @app.get("/v1/documents/{doc_id}/evidence/{evidence_id}")
    def get_document_evidence(doc_id: str, evidence_id: str) -> dict[str, Any]:
        located = _evidence_locator.lookup(doc_id, evidence_id)
        if located is None:
            raise HTTPException(status_code=404, detail="evidence_not_found")
        return located.model_dump(mode="json")

    @app.get("/v1/sessions")
    def list_sessions(
        query: str = "",
        status: str = "",
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        if query.strip():
            records = _session_store.search(query.strip(), status=status or None, limit=limit)
        else:
            records = _session_store.list(status=status or None, limit=limit)
        return {"sessions": [_session_dict(item) for item in records], "query": query, "status": status, "limit": limit}

    @app.get("/v1/sessions/{thread_id}")
    def get_session(thread_id: str) -> dict[str, Any]:
        record = _session_store.get(thread_id)
        if record is None:
            raise HTTPException(status_code=404, detail="session_not_found")
        return _session_dict(record)

    @app.get("/v1/sessions/{thread_id}/export")
    def export_session(thread_id: str, format: str = "json") -> Response:
        normalized_format = format.strip().lower()
        if normalized_format not in {"json", "markdown", "md"}:
            raise HTTPException(status_code=400, detail="unsupported_export_format")
        try:
            exported = _session_store.export(thread_id, format="markdown" if normalized_format == "md" else normalized_format)
        except KeyError:
            raise HTTPException(status_code=404, detail="session_not_found") from None
        if isinstance(exported, (dict, list)):
            content = json.dumps(exported, ensure_ascii=False, indent=2)
        else:
            content = str(exported)
        media_type = "text/markdown; charset=utf-8" if normalized_format in {"markdown", "md"} else "application/json"
        suffix = "md" if normalized_format in {"markdown", "md"} else "json"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="fingraph-{thread_id}.{suffix}"'},
        )

    @app.post("/v1/sessions/{thread_id}/replay")
    def replay_session(thread_id: str, replay_request: SessionReplayRequest | None = None) -> Any:
        replay_request = replay_request or SessionReplayRequest()
        try:
            payload = _session_store.replay_payload(thread_id)
        except SessionReplayError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except KeyError:
            raise HTTPException(status_code=404, detail="session_not_found") from None
        if not replay_request.execute:
            return {"thread_id": thread_id, "dry_run": True, "payload": payload}
        try:
            replay_chat_request = ChatRequest.model_validate(payload)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"invalid_replay_payload:{type(exc).__name__}") from None
        return chat(replay_chat_request)

    @app.get("/v1/sessions/{thread_id}/trace")
    def get_trace(thread_id: str) -> dict[str, Any]:
        return {"thread_id": thread_id, "trace": _trace_store.get(thread_id)}

    @app.get("/v1/upstream/finmemagent/health")
    def finmemagent_health() -> dict[str, Any]:
        return _finmem_bridge.health()

    @app.post("/v1/upstream/finmemagent/plan")
    def finmemagent_plan(request: ChatRequest) -> dict[str, Any]:
        return _finmem_bridge.plan(request.query, doc_ids=request.doc_ids, token_budget=request.token_budget)

    @app.on_event("shutdown")
    def shutdown_runtime() -> None:
        if _checkpoint_runtime:
            _checkpoint_runtime.close()
        _qdrant.close()
else:
    app = None
