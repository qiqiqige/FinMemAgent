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
    from fastapi import FastAPI, File, HTTPException, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.staticfiles import StaticFiles
except ImportError:  # pragma: no cover
    FastAPI = None  # type: ignore

from backend.app.agents.coordinator import MultiAgentCoordinator
from backend.app.agents.model_router import LogicalAgentRouter, ROLE_PROMPTS
from backend.app.compression.context_policy import ContextCompressor
from backend.app.document import DocumentParser, DocumentStore
from backend.app.graph.workflow import build_graph
from backend.app.infra.cache import RedisEvidenceCache
from backend.app.infra.checkpoint import PostgresCheckpointRuntime
from backend.app.integrations.finmemagent_bridge import FinMemAgentBridge
from backend.app.infra.status import infrastructure_status
from backend.app.model_client import OpenAICompatibleClient
from backend.app.memory.budget import estimate_tokens
from backend.app.observability import TraceStore
from backend.app.observability.telemetry import TelemetryManager
from backend.app.retrieval.service import RetrievalService
from backend.app.retrieval.qdrant_store import QdrantEvidenceStore
from backend.app.rl.reward import compute_reward
from backend.app.schemas import (
    AgentInvokeRequest,
    CandidateEvidence,
    ChatRequest,
    ChatResponse,
    Citation,
    DocumentUploadResponse,
    RewardRequest,
)
from backend.app.settings import settings
from backend.app.tools.builtin import build_default_registry


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_checkpoint_runtime = PostgresCheckpointRuntime(settings.postgres_dsn) if settings.postgres_dsn else None
_checkpointer = _checkpoint_runtime.open() if _checkpoint_runtime else None
_graph = build_graph(_checkpointer)
_parser = DocumentParser()
_document_store = DocumentStore(settings.document_store_dir)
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
        return _model_client.health()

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
            return ChatResponse(
                thread_id=thread_id,
                status="failed",
                answer="Agent runtime failed before producing a verified answer.",
                token_budget=request.token_budget,
                warnings=[type(exc).__name__],
            )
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
        return ChatResponse(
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
            root = Path(settings.upload_dir)
            root.mkdir(parents=True, exist_ok=True)
            (root / f"{parsed.manifest.doc_id}{suffix}").write_bytes(content)
            _document_store.put(parsed)
            _retrieval.add_result(parsed)
            _qdrant.upsert_chunks(parsed.chunks)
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
            return DocumentUploadResponse(doc_id="", filename=filename, status="failed", error=type(exc).__name__)

    @app.get("/v1/documents")
    def list_documents() -> dict[str, Any]:
        return {"documents": [item.model_dump(mode="json") for item in _document_store.manifests()]}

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
