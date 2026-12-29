from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "local")
    app_name: str = os.getenv("APP_NAME", "FinGraph Insight")
    assistant_name: str = os.getenv("ASSISTANT_NAME", "稽言 Jiyan")
    model_base_url: str = os.getenv("MODEL_BASE_URL", "http://localhost:8001/v1")
    model_name: str = os.getenv("MODEL_NAME", "Qwen/Qwen3-0.6B")
    model_api_key: str = os.getenv("MODEL_API_KEY", "")
    enable_model_calls: bool = os.getenv("ENABLE_MODEL_CALLS", "0") == "1"
    max_context_tokens: int = int(os.getenv("MAX_CONTEXT_TOKENS", "12000"))
    max_tool_calls: int = int(os.getenv("MAX_TOOL_CALLS", "12"))
    upload_dir: str = os.getenv("UPLOAD_DIR", "runtime/uploads")
    document_store_dir: str = os.getenv("DOCUMENT_STORE_DIR", "runtime/documents")
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "50"))
    finmemagent_root: str = os.getenv("FINMEMAGENT_ROOT", ".")
    finmem_index_path: str = os.getenv("FINMEM_INDEX_PATH", "")
    postgres_dsn: str = os.getenv("POSTGRES_DSN", "")
    redis_url: str = os.getenv("REDIS_URL", "")
    qdrant_url: str = os.getenv("QDRANT_URL", "")
    observability_endpoint: str = os.getenv("OBSERVABILITY_ENDPOINT", "")
    cors_origins: str = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173,http://localhost:8080")

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


settings = Settings()
