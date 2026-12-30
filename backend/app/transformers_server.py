from __future__ import annotations

"""Small OpenAI-compatible Transformers server for Windows GPU deployment.

This server intentionally keeps one model process and exposes the same API
contract consumed by ``LogicalAgentRouter``. It is a straightforward
Transformers implementation, without vLLM-specific optimizations.
"""

import os
import time
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str = "Qwen/Qwen3-0.6B"
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = 0.0
    max_tokens: int = Field(default=512, ge=1, le=4096)
    stream: bool = False


app = FastAPI(title="FinGraph Transformers Model Server", version="0.1.0")
_tokenizer: Any | None = None
_model: Any | None = None
_model_path: str = os.getenv("MODEL_PATH", "models/modelscope/Qwen/Qwen3-0___6B")
_model_name: str = os.getenv("MODEL_NAME", "Qwen/Qwen3-0.6B")
_load_error: str | None = None


def load_model() -> None:
    global _tokenizer, _model, _load_error
    if _model is not None:
        return
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        _tokenizer = AutoTokenizer.from_pretrained(_model_path, trust_remote_code=True)
        device_map = os.getenv("MODEL_DEVICE", "auto")
        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
        _model = AutoModelForCausalLM.from_pretrained(
            _model_path,
            torch_dtype=dtype,
            device_map=device_map,
            trust_remote_code=True,
        )
        _model.eval()
        _load_error = None
    except Exception as exc:
        _load_error = f"{type(exc).__name__}: {exc}"
        raise


def _render_messages(messages: list[ChatMessage]) -> str:
    payload = [item.model_dump() for item in messages]
    try:
        return _tokenizer.apply_chat_template(payload, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        return _tokenizer.apply_chat_template(payload, tokenize=False, add_generation_prompt=True)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok" if _model is not None else "not_loaded",
        "model": _model_name,
        "model_path": _model_path,
        "cuda": bool(_model is not None and any(str(parameter.device).startswith("cuda") for parameter in _model.parameters())),
        "error": _load_error,
    }


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {"object": "list", "data": [{"id": _model_name, "object": "model", "owned_by": "local-transformers"}]}


@app.post("/v1/chat/completions")
def chat_completions(request: ChatCompletionRequest) -> dict[str, Any]:
    if request.stream:
        raise HTTPException(status_code=400, detail="streaming is not implemented in the local Transformers server")
    try:
        load_model()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"model_load_failed:{type(exc).__name__}") from exc
    import torch

    prompt = _render_messages(request.messages)
    encoded = _tokenizer(prompt, return_tensors="pt")
    device = next(_model.parameters()).device
    encoded = {key: value.to(device) for key, value in encoded.items()}
    started = time.perf_counter()
    with torch.inference_mode():
        generated = _model.generate(
            **encoded,
            max_new_tokens=request.max_tokens,
            do_sample=request.temperature > 0,
            temperature=max(request.temperature, 1e-5),
            pad_token_id=_tokenizer.eos_token_id,
        )
    completion_ids = generated[0][encoded["input_ids"].shape[1] :]
    content = _tokenizer.decode(completion_ids, skip_special_tokens=True).strip()
    prompt_tokens = int(encoded["input_ids"].shape[1])
    completion_tokens = int(completion_ids.shape[0])
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": request.model or _model_name,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "system_fingerprint": f"transformers-{round(time.perf_counter() - started, 3)}s",
    }
