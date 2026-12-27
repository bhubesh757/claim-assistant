"""LLM provider calls. Each returns (json_text, meta) or raises LLMError. No retries here."""
from __future__ import annotations

import json
from functools import lru_cache

import httpx

from app.config import get_settings


class LLMError(RuntimeError):
    pass


class Truncated(LLMError):
    pass


@lru_cache(maxsize=16)
def _ollama_can_think(url: str, model: str) -> bool | None:
    """True/False from /api/show capabilities; None if unknown (then we don't send `think`)."""
    try:
        r = httpx.post(f"{url}/api/show", json={"model": model}, timeout=10)
        r.raise_for_status()
        return "thinking" in (r.json().get("capabilities") or [])
    except (httpx.HTTPError, ValueError):
        return None


def ollama_chat(messages: list[dict], schema: dict, model: str, timeout: float,
                num_predict: int) -> tuple[str, dict]:
    url = get_settings().ollama_url
    payload: dict = {"model": model, "messages": messages, "format": schema, "stream": False,
                     "options": {"temperature": 0, "num_ctx": 4096, "num_predict": num_predict}}
    if _ollama_can_think(url, model):
        payload["think"] = False
    try:
        r = httpx.post(f"{url}/api/chat", json=payload, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except httpx.TimeoutException as e:
        raise LLMError(f"timeout after {timeout:.0f}s") from e
    except httpx.HTTPStatusError as e:
        raise LLMError(f"ollama HTTP {e.response.status_code}: {e.response.text[:200]}") from e
    except (httpx.HTTPError, ValueError) as e:
        raise LLMError(f"ollama error: {type(e).__name__}: {e}") from e
    meta = {"prompt_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count"),
            "done_reason": data.get("done_reason")}
    if data.get("done_reason") == "length":
        raise Truncated(f"output truncated at {num_predict} tokens")
    content = (data.get("message") or {}).get("content") or ""
    if not content.strip():
        raise LLMError("empty response")
    return content, meta


def anthropic_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(get_settings().anthropic_api_key)


def anthropic_chat(messages: list[dict], schema: dict, model: str, timeout: float,
                   num_predict: int) -> tuple[str, dict]:
    """Structured output via a forced tool call whose input_schema is the draft schema."""
    import anthropic

    s = get_settings()
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    convo = [m for m in messages if m["role"] != "system"]
    client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=timeout, max_retries=0)
    try:
        resp = client.messages.create(
            model=model, max_tokens=num_predict, system=system, messages=convo,
            tools=[{"name": "submit_draft", "description": "Submit the claim note draft.", "input_schema": schema}],
            tool_choice={"type": "tool", "name": "submit_draft"})
    except anthropic.APITimeoutError as e:
        raise LLMError(f"timeout after {timeout:.0f}s") from e
    except anthropic.APIError as e:
        raise LLMError(f"anthropic error: {type(e).__name__}: {str(e)[:200]}") from e
    meta = {"prompt_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
            "done_reason": resp.stop_reason}
    if resp.stop_reason == "max_tokens":
        raise Truncated(f"output truncated at {num_predict} tokens")
    if resp.stop_reason == "refusal":
        raise LLMError("model refused")
    for block in resp.content:
        if block.type == "tool_use":
            return json.dumps(block.input), meta
    raise LLMError("no tool_use block in response")


def gemini_chat(messages: list[dict], schema: dict, model: str, timeout: float,
                num_predict: int) -> tuple[str, dict]:
    """REST generateContent with responseMimeType application/json + responseJsonSchema.

    The key goes only in the x-goog-api-key header (never the URL, never logs). temperature 0 is sent,
    but Gemini 3.6 Flash and newer ignore it. Thinking tokens count against maxOutputTokens, so the
    budget gets headroom on top of num_predict.
    """
    s = get_settings()
    if not s.gemini_api_key:
        raise LLMError("gemini key not configured")
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages if m["role"] != "system"]
    payload = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
               "generationConfig": {"temperature": 0, "maxOutputTokens": num_predict + 4096,
                                    "responseMimeType": "application/json", "responseJsonSchema": schema}}
    try:
        r = httpx.post(f"{s.gemini_url}/models/{model}:generateContent", json=payload, timeout=timeout,
                       headers={"x-goog-api-key": s.gemini_api_key})
        r.raise_for_status()
        data = r.json()
    except httpx.TimeoutException as e:
        raise LLMError(f"timeout after {timeout:.0f}s") from e
    except httpx.HTTPStatusError as e:
        raise LLMError(f"gemini HTTP {e.response.status_code}: {e.response.text[:200]}") from e
    except (httpx.HTTPError, ValueError) as e:
        raise LLMError(f"gemini error: {type(e).__name__}") from e
    usage = data.get("usageMetadata") or {}
    block = (data.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise LLMError(f"gemini blocked the prompt: {block}")
    cands = data.get("candidates") or []
    if not cands:
        raise LLMError("gemini returned no candidates")
    finish = cands[0].get("finishReason")
    meta = {"prompt_tokens": usage.get("promptTokenCount"), "output_tokens": usage.get("candidatesTokenCount"),
            "done_reason": finish}
    if finish == "MAX_TOKENS":
        raise Truncated(f"output truncated at {payload['generationConfig']['maxOutputTokens']} tokens")
    if finish not in (None, "STOP"):
        raise LLMError(f"gemini stopped: {finish}")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        raise LLMError("empty response")
    return text, meta
