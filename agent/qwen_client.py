from __future__ import annotations

"""Qwen API client — thin wrapper around OpenAI-compatible chat completions.

Uses Qwen3.6-Plus by default. Supports structured JSON output,
response caching, automatic retry with backoff, token usage tracking,
and batch relevance scoring for retrieval reranking.
"""

import json
import logging
import os
import time
import urllib.request
import urllib.error
from typing import Any

_SLEEP = time.sleep

logger = logging.getLogger("qwen_client")


def _extract_json_balanced(content: str) -> dict[str, Any]:
    """Extract JSON from content using balanced brace matching.

    First tries non-greedy regex to find a JSON object.
    If that fails, uses balanced brace counting from the first '{'.
    Logs warnings on parse failures for diagnostics.
    """
    import re

    # Try non-greedy regex first (handles simple cases)
    m = re.search(r"\{[\s\S]*?\}", content)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    # Try balanced brace matching
    try:
        start = content.index("{")
        depth = 0
        end = start
        for i in range(start, len(content)):
            ch = content[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if depth == 0:
            return json.loads(content[start:end])
    except (ValueError, json.JSONDecodeError):
        pass

    # Last resort: try greedy regex
    m = re.search(r"\{[\s\S]*\}", content)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    logger.warning("JSON parse failed, returning {}. content[:200]: %s", content[:200])
    return {}


def _truncate_sentence_aware(text: str, max_chars: int = 800) -> str:
    """Truncate text at sentence boundaries to avoid broken text."""
    if len(text) <= max_chars:
        return text

    half = max_chars // 2
    first_part = text[:half]
    last_part = text[-half:]

    # Cut first part at last sentence boundary
    for sep in ("。", "\n", "；", "，", ".", ";", ","):
        idx = first_part.rfind(sep)
        if idx > half * 0.5:  # At least 50% of half retained
            first_part = first_part[:idx + 1]
            break

    # Start last part at first sentence boundary
    for sep in ("。", "\n", "；", "，", ".", ";", ","):
        idx = last_part.find(sep)
        if 0 < idx < half * 0.3:  # Skip small leading fragments
            last_part = last_part[idx + 1:]
            break

    return first_part + "\n...[截断]...\n" + last_part


class QwenClient:
    """Minimal Qwen chat-completions client via DashScope / Aliyun Bailian."""

    def __init__(self, config: dict[str, Any] | None = None):
        cfg = config or {}
        model_cfg = cfg.get("model", {})
        api_cfg = cfg.get("api", {})

        self.model_name = model_cfg.get("name", "qwen3.6-plus")
        self.fast_name = model_cfg.get("fast_name", "qwen3.6-flash")
        self.temperature = model_cfg.get("temperature", 0.0)
        self.max_tokens = model_cfg.get("max_tokens", 4096)
        self.max_retries = model_cfg.get("max_retries", 3)
        # Increased timeout for long reasoning calls
        self.timeout = model_cfg.get("timeout", 180)

        self.base_url = api_cfg.get(
            "base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        self.api_key = os.environ.get(api_cfg.get("api_key_env", "DASHSCOPE_API_KEY"), "")

        self._cache: dict[str, dict[str, Any]] | None = (
            {} if model_cfg.get("cache_enabled", True) else None
        )
        self._total_prompt = 0
        self._total_completion = 0

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    def available(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------
    # Core chat
    # ------------------------------------------------------------------

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        """Send a chat-completion request.

        Returns {"content": str, "prompt_tokens": int, "completion_tokens": int,
                 "total_tokens": int}
        """
        model_name = model or self.model_name
        temp = temperature if temperature is not None else self.temperature
        mt = max_tokens if max_tokens is not None else self.max_tokens

        body: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temp,
            "max_tokens": mt,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        # Check cache
        cache_key = None
        if self._cache is not None:
            cache_key = json.dumps(body, sort_keys=True, ensure_ascii=False)
            if cache_key in self._cache:
                return dict(self._cache[cache_key])

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                req = urllib.request.Request(
                    f"{self.base_url}/chat/completions",
                    data=json.dumps(body).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    method="POST",
                )
                resp = urllib.request.urlopen(req, timeout=self.timeout)
                data = json.loads(resp.read().decode("utf-8"))

                choice = data["choices"][0]
                content = choice["message"].get("content", "") or ""
                usage = data.get("usage", {})
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)

                result = {
                    "content": content,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                }

                if self._cache is not None and cache_key is not None:
                    self._cache[cache_key] = dict(result)

                self._total_prompt += prompt_tokens
                self._total_completion += completion_tokens

                return result

            except urllib.error.HTTPError as e:
                last_err = e
                body_text = ""
                try:
                    body_text = e.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                if e.code == 429:
                    # Rate limit — exponential backoff up to 90s
                    wait = min(2 ** attempt * 2, 90)
                    _SLEEP(wait)
                    continue
                if e.code >= 500:
                    # Server error — exponential backoff up to 60s
                    wait = min(2 ** attempt * 2, 60)
                    _SLEEP(wait)
                    continue
                raise RuntimeError(
                    f"Qwen API HTTP {e.code}: {body_text[:300]}"
                ) from e
            except (urllib.error.URLError, OSError) as e:
                last_err = e
                if attempt < self.max_retries:
                    wait = min(2 ** attempt * 2, 60)
                    _SLEEP(wait)
                    continue
                raise RuntimeError(f"Qwen API connection error: {e}") from e

        raise RuntimeError(f"Qwen API retries exhausted: {last_err}")

    # ------------------------------------------------------------------
    # Batch relevance scoring (for retrieval reranking)
    # ------------------------------------------------------------------

    def batch_score(
        self,
        question: str,
        options: dict[str, str],
        chunks: list[dict[str, Any]],
        batch_size: int = 10,
    ) -> list[dict[str, Any]]:
        """Score chunk relevance to a question using qwen3.6-flash.

        Batches chunks into groups for efficient scoring. Uses flash model
        for cost efficiency. Returns chunks with '_relevance_score' added.

        Args:
            question: The question text.
            options: Dict of option letters to option texts.
            chunks: List of chunk dicts (each must have 'text' and 'chunk_id').
            batch_size: Chunks per scoring batch (default 10).

        Returns:
            List of chunks with '_relevance_score' (float 0-5) added,
            sorted by score descending.
        """
        if not chunks:
            return []

        if not self.available():
            # Fallback: score by keyword density
            return _keyword_fallback_score(question, options, chunks)

        # Build option summary
        option_lines = "\n".join(
            f"选项{k}: {v[:120]}" for k, v in sorted(options.items())
        )

        all_scored: list[dict[str, Any]] = []

        for batch_start in range(0, len(chunks), batch_size):
            batch = chunks[batch_start:batch_start + batch_size]

            # Build scoring prompt
            chunk_lines: list[str] = []
            for i, chunk in enumerate(batch):
                text = chunk.get("text", "")
                # Sentence-aware truncation for long chunks
                if len(text) > 800:
                    text = _truncate_sentence_aware(text, max_chars=800)
                chunk_lines.append(f"[{i + 1}] {text}")

            chunks_text = "\n\n".join(chunk_lines)

            scoring_prompt = f"""请对以下文本片段与问题的相关性进行评分。

问题：{question[:300]}

{option_lines}

文本片段：
{chunks_text}

评分标准(1-5分)：
- 5分：文本直接包含问题或选项所需的关键事实（数值、条款、名称、日期等）
- 4分：文本与问题高度相关，提供了重要背景或部分答案
- 3分：文本与问题相关，但需要推理才能连接
- 2分：文本与问题领域相关但内容关系弱
- 1分：文本与问题几乎无关

仅输出JSON对象，格式：{{"scores": {{"1": 4, "2": 2, ...}}}}"""

            messages = [
                {"role": "system", "content": "你是金融文档相关性评估专家。仅输出JSON。"},
                {"role": "user", "content": scoring_prompt},
            ]

            try:
                resp_data = self.chat_json(
                    messages,
                    model=self.fast_name,  # Use flash for cost efficiency
                    temperature=0.0,
                    max_tokens=256,
                )
                scores_dict = resp_data.get("scores", {})

                # Apply scores to chunks
                for i, chunk in enumerate(batch):
                    idx_str = str(i + 1)
                    score = scores_dict.get(idx_str, scores_dict.get(i + 1, 0))
                    if isinstance(score, str):
                        try:
                            score = float(score)
                        except ValueError:
                            score = 0
                    chunk = dict(chunk)
                    # Bonus: numeric density bonus (0-1 extra)
                    import re
                    num_count = len(re.findall(r'\d+\.?\d*', chunk.get("text", "")))
                    num_bonus = min(1.0, num_count / 20.0)
                    chunk["_relevance_score"] = float(score) + num_bonus
                    all_scored.append(chunk)

            except Exception:
                # Fallback: keyword density scoring for this batch
                for chunk in batch:
                    chunk = dict(chunk)
                    chunk["_relevance_score"] = _simple_keyword_score(
                        question, options, chunk
                    )
                    all_scored.append(chunk)

        # Sort by relevance score descending
        all_scored.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)
        return all_scored

    # ------------------------------------------------------------------
    # Model routing support
    # ------------------------------------------------------------------

    def chat_for_stage(
        self,
        messages: list[dict[str, str]],
        *,
        stage: str = "option_judge",
        difficulty: str = "medium",
        json_mode: bool = False,
        **overrides,
    ) -> dict[str, Any]:
        """Chat with automatic model selection based on pipeline stage."""
        from agent.reasoning.model_router import get_model_router

        router = get_model_router()
        kwargs = router.get_chat_kwargs(stage, difficulty)
        kwargs.update(overrides)
        return self.chat(messages, json_mode=json_mode, **kwargs)

    def chat_json_for_stage(
        self,
        messages: list[dict[str, str]],
        *,
        stage: str = "option_judge",
        difficulty: str = "medium",
        **overrides,
    ) -> dict[str, Any]:
        """JSON-mode chat with automatic model selection."""
        result = self.chat_for_stage(
            messages, stage=stage, difficulty=difficulty, json_mode=True, **overrides,
        )
        content = result["content"]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = _extract_json_balanced(content)

        if isinstance(parsed, list):
            parsed = {"data": parsed}
        if not isinstance(parsed, dict):
            parsed = {}
        parsed["_usage"] = {
            "prompt_tokens": result["prompt_tokens"],
            "completion_tokens": result["completion_tokens"],
            "total_tokens": result["total_tokens"],
        }
        return parsed

    # ------------------------------------------------------------------
    # Convenience methods
    # ------------------------------------------------------------------

    def chat_text(self, messages: list[dict[str, str]], **kw) -> str:
        """Return only the text content of the response."""
        return self.chat(messages, **kw)["content"]

    def chat_json(
        self,
        messages: list[dict[str, str]],
        **kw,
    ) -> dict[str, Any]:
        """Chat with json_object mode, parse and return the JSON dict."""
        result = self.chat(messages, json_mode=True, **kw)
        content = result["content"]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = _extract_json_balanced(content)

        if isinstance(parsed, list):
            parsed = {"data": parsed}
        if not isinstance(parsed, dict):
            parsed = {}
        parsed["_usage"] = {
            "prompt_tokens": result["prompt_tokens"],
            "completion_tokens": result["completion_tokens"],
            "total_tokens": result["total_tokens"],
        }
        return parsed

    def batch_chat(
        self,
        requests: list[dict[str, Any]],
        **kw,
    ) -> list[dict[str, Any]]:
        """Run multiple chat requests sequentially."""
        results: list[dict[str, Any]] = []
        for req in requests:
            results.append(self.chat(req["messages"], **kw))
        return results

    # ------------------------------------------------------------------
    # Token accounting
    # ------------------------------------------------------------------

    @property
    def total_prompt_tokens(self) -> int:
        return self._total_prompt

    @property
    def total_completion_tokens(self) -> int:
        return self._total_completion

    @property
    def total_tokens(self) -> int:
        return self._total_prompt + self._total_completion


# ------------------------------------------------------------------
# Fallback scoring functions (used when API is unavailable)
# ------------------------------------------------------------------

def _keyword_fallback_score(
    question: str,
    options: dict[str, str],
    chunks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Score chunks by keyword overlap when API is unavailable."""
    import re

    scored = []
    for chunk in chunks:
        c = dict(chunk)
        c["_relevance_score"] = _simple_keyword_score(question, options, c)
        scored.append(c)

    scored.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)
    return scored


def _simple_keyword_score(
    question: str,
    options: dict[str, str],
    chunk: dict[str, Any],
) -> float:
    """Simple keyword density + numeric density score."""
    import re

    text = chunk.get("text", "")
    if not text:
        return 0.0

    # Extract keywords from question and options (simple character bigrams)
    all_text = question + " " + " ".join(options.values())

    # Count keyword hits
    score = 0.0
    # Split into meaningful keywords (2-4 char sequences)
    keywords = set()
    for word_len in (2, 3, 4):
        for i in range(len(all_text) - word_len + 1):
            kw = all_text[i:i + word_len]
            if re.search(r'[一-鿿\d]{' + str(word_len) + r'}', kw):
                keywords.add(kw)

    hit_count = sum(1 for kw in keywords if kw in text)
    score += min(5.0, hit_count * 0.2)

    # Numeric density bonus
    num_count = len(re.findall(r'\d+\.?\d*', text))
    score += min(1.0, num_count / 10.0)

    # Chunk type bonus
    chunk_type = chunk.get("chunk_type", "paragraph")
    if chunk_type == "table":
        score += 1.0
    elif chunk_type == "clause":
        score += 0.5

    return score


# ------------------------------------------------------------------
# Singleton management
# ------------------------------------------------------------------

import threading as _threading

_client_instance: QwenClient | None = None
_client_lock = _threading.Lock()


def get_client(config: dict[str, Any] | None = None) -> QwenClient:
    """Get or create the singleton QwenClient (thread-safe DCL)."""
    global _client_instance
    if _client_instance is None:
        with _client_lock:
            if _client_instance is None:
                _client_instance = QwenClient(config)
    return _client_instance


def reset_client() -> None:
    """Reset the singleton (useful for testing)."""
    global _client_instance
    with _client_lock:
        _client_instance = None
