"""Embedding provider contracts and local adapters.

The provider surface is intentionally small so Qdrant lifecycle code can swap
between deterministic development vectors, an OpenAI-compatible endpoint, or a
local Transformers callable without changing index orchestration.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Sequence


@dataclass(frozen=True)
class EmbeddingSpec:
    provider_name: str
    model_name: str
    model_revision: str
    dimensions: int
    distance: str = "cosine"
    normalize: bool = True

    @property
    def fingerprint(self) -> str:
        payload = {
            "provider_name": self.provider_name,
            "model_name": self.model_name,
            "model_revision": self.model_revision,
            "dimensions": self.dimensions,
            "distance": self.distance,
            "normalize": self.normalize,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "provider_name": self.provider_name,
            "model_name": self.model_name,
            "model_revision": self.model_revision,
            "dimensions": self.dimensions,
            "distance": self.distance,
            "normalize": self.normalize,
            "fingerprint": self.fingerprint,
        }


class EmbeddingProvider(Protocol):
    @property
    def spec(self) -> EmbeddingSpec:
        ...

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        ...

    def embed_query(self, text: str) -> List[float]:
        ...


def _normalize(vector: Sequence[float]) -> List[float]:
    values = [float(value) for value in vector]
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0.0:
        return values
    return [value / norm for value in values]


def _validate_vectors(vectors: Iterable[Sequence[float]], dimensions: int, normalize: bool) -> List[List[float]]:
    output: List[List[float]] = []
    for vector in vectors:
        values = [float(value) for value in vector]
        if len(values) != dimensions:
            raise ValueError("embedding dimension mismatch: expected %d, got %d" % (dimensions, len(values)))
        if not all(math.isfinite(value) for value in values):
            raise ValueError("embedding contains a non-finite value")
        output.append(_normalize(values) if normalize else values)
    return output


class DeterministicEmbeddingProvider:
    """Small, reproducible provider for smoke tests and local development."""

    def __init__(
        self,
        dimensions: int = 64,
        *,
        model_name: str = "deterministic-hash",
        model_revision: str = "v1",
        distance: str = "cosine",
        normalize: bool = True,
    ) -> None:
        if dimensions < 1:
            raise ValueError("dimensions must be positive")
        self._spec = EmbeddingSpec(
            provider_name="deterministic",
            model_name=model_name,
            model_revision=model_revision,
            dimensions=dimensions,
            distance=distance,
            normalize=normalize,
        )

    @property
    def spec(self) -> EmbeddingSpec:
        return self._spec

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        from backend.app.retrieval.qdrant_store import deterministic_embedding

        vectors = [deterministic_embedding(str(text), self.spec.dimensions) for text in texts]
        return _validate_vectors(vectors, self.spec.dimensions, self.spec.normalize)

    def embed_query(self, text: str) -> List[float]:
        return self.embed_documents([text])[0]


class CallableEmbeddingProvider:
    """Adapter for local Transformers, sentence-transformers, or test callables."""

    def __init__(
        self,
        embed_documents: Callable[[Sequence[str]], Iterable[Sequence[float]]],
        *,
        dimensions: int,
        provider_name: str = "callable",
        model_name: str = "custom",
        model_revision: str = "unknown",
        distance: str = "cosine",
        normalize: bool = True,
        embed_query: Optional[Callable[[str], Sequence[float]]] = None,
    ) -> None:
        self._embed_documents = embed_documents
        self._embed_query = embed_query
        self._spec = EmbeddingSpec(
            provider_name=provider_name,
            model_name=model_name,
            model_revision=model_revision,
            dimensions=dimensions,
            distance=distance,
            normalize=normalize,
        )

    @property
    def spec(self) -> EmbeddingSpec:
        return self._spec

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        values = list(self._embed_documents([str(text) for text in texts]))
        if len(values) != len(texts):
            raise ValueError("embedding provider returned a different number of vectors")
        return _validate_vectors(values, self.spec.dimensions, self.spec.normalize)

    def embed_query(self, text: str) -> List[float]:
        if self._embed_query is not None:
            return _validate_vectors([self._embed_query(str(text))], self.spec.dimensions, self.spec.normalize)[0]
        return self.embed_documents([text])[0]


class OpenAICompatibleEmbeddingProvider(CallableEmbeddingProvider):
    """Embedding adapter for an OpenAI-compatible ``/embeddings`` endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        dimensions: int,
        api_key: Optional[str] = None,
        model_revision: str = "remote",
        timeout_seconds: float = 30.0,
        normalize: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or os.getenv("EMBEDDING_API_KEY", "")
        self.timeout_seconds = timeout_seconds
        self._spec = EmbeddingSpec(
            provider_name="openai_compatible",
            model_name=model_name,
            model_revision=model_revision,
            dimensions=dimensions,
            distance="cosine",
            normalize=normalize,
        )

    @property
    def spec(self) -> EmbeddingSpec:
        return self._spec

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        try:
            import httpx  # type: ignore
        except ImportError as exc:
            raise RuntimeError("httpx is required for the OpenAI-compatible embedding provider") from exc
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        payload = {"model": self.spec.model_name, "input": [str(text) for text in texts]}
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(self.base_url + "/embeddings", headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        records = sorted(body.get("data", []), key=lambda item: int(item.get("index", 0)))
        return _validate_vectors([record.get("embedding", []) for record in records], self.spec.dimensions, self.spec.normalize)


def build_embedding_provider(
    *,
    provider_name: str = "deterministic",
    dimensions: int = 64,
    model_name: str = "deterministic-hash",
    model_revision: str = "v1",
    **kwargs: Any,
) -> EmbeddingProvider:
    normalized = provider_name.strip().lower()
    if normalized in {"deterministic", "hash", "smoke"}:
        return DeterministicEmbeddingProvider(
            dimensions=dimensions,
            model_name=model_name,
            model_revision=model_revision,
            normalize=bool(kwargs.get("normalize", True)),
        )
    if normalized in {"openai", "openai_compatible", "remote"}:
        return OpenAICompatibleEmbeddingProvider(
            base_url=str(kwargs.get("base_url") or os.getenv("EMBEDDING_BASE_URL", "")),
            model_name=model_name,
            dimensions=dimensions,
            api_key=kwargs.get("api_key"),
            model_revision=model_revision,
            timeout_seconds=float(kwargs.get("timeout_seconds", 30.0)),
            normalize=bool(kwargs.get("normalize", True)),
        )
    raise ValueError("unsupported embedding provider: " + provider_name)


__all__ = [
    "EmbeddingProvider",
    "EmbeddingSpec",
    "DeterministicEmbeddingProvider",
    "CallableEmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    "build_embedding_provider",
]
