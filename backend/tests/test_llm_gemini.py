"""Gemini provider tests. HTTP is faked; no key or network needed."""
from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app.config import get_settings
from app.contracts import BBox, Clause, Finding
from app.llm import draft_note, providers
from app.llm.prompt import draft_schema

KEY = "test-key-123"


@pytest.fixture(autouse=True)
def clean_db():
    """Override the backend conftest's autouse truncate: these tests do not use a DB."""
    yield


@pytest.fixture
def settings(monkeypatch):
    def apply(**kw):
        for k, v in kw.items():
            monkeypatch.setenv(k.upper(), str(v))
        get_settings.cache_clear()
        return get_settings()
    yield apply
    get_settings.cache_clear()


FS = [Finding(id=uuid.uuid4(), photo_id=uuid.uuid4(), damage_class="glass_shatter", score=0.9, severity="severe",
              bbox=BBox(x=0, y=0, w=0.5, h=0.5), model_version="test")]
CLAUSES = [Clause(id="PLUS-2025-8.1", policy_version="PLUS-2025", section="8.1", title="Glass cover",
                  body="Windscreen replacement has no excess.")]


def body(clause="PLUS-2025-8.1") -> str:
    return json.dumps({"summary": "Windscreen shattered.", "recommendation": "Adjuster to confirm glass partner.",
                       "caveats": [], "items": [{"finding_id": str(FS[0].id), "damage_class": "glass_shatter",
                                                 "severity": "severe", "assessment": "Covered, no excess.",
                                                 "clause_ids": [clause], "coverage": "covered"}]})


def reply(text: str | None = None, finish="STOP", **extra) -> dict:
    d = {"candidates": [{"content": {"role": "model", "parts": [{"text": text or body()}]}, "finishReason": finish}],
         "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50}}
    d.update(extra)
    return d


class FakePost:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        status, data = r if isinstance(r, tuple) else (200, r)
        return httpx.Response(status, json=data, request=httpx.Request("POST", url))


def test_gemini_is_default_provider(settings, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert settings().llm_provider == "gemini"


def test_no_key_falls_back_to_template_without_http(settings, monkeypatch):
    settings(llm_provider="gemini", gemini_api_key="")
    fake = FakePost()
    monkeypatch.setattr(providers.httpx, "post", fake)
    r = draft_note(FS, CLAUSES, "stone hit")
    assert not r.valid and r.generated_by == "template"
    assert r.invalid_reason == "gemini key not configured"
    assert fake.calls == []


def test_request_shape_and_key_only_in_header(settings, monkeypatch):
    s = settings(gemini_api_key=KEY, gemini_model="gemini-test")
    fake = FakePost(reply())
    monkeypatch.setattr(providers.httpx, "post", fake)
    schema = draft_schema(FS, CLAUSES)
    msgs = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "U1"},
            {"role": "assistant", "content": "A1"}, {"role": "user", "content": "U2"}]
    text, meta = providers.gemini_chat(msgs, schema, "gemini-test", 30, 500)
    assert json.loads(text)["items"][0]["clause_ids"] == ["PLUS-2025-8.1"]
    assert meta == {"prompt_tokens": 100, "output_tokens": 50, "done_reason": "STOP"}
    call = fake.calls[0]
    assert call["url"] == f"{s.gemini_url}/models/gemini-test:generateContent"
    assert KEY not in call["url"] and call["headers"] == {"x-goog-api-key": KEY}
    p = call["json"]
    assert p["systemInstruction"] == {"parts": [{"text": "SYS"}]}
    assert [c["role"] for c in p["contents"]] == ["user", "model", "user"]
    g = p["generationConfig"]
    assert g["responseMimeType"] == "application/json" and g["responseJsonSchema"] == schema
    assert g["temperature"] == 0 and g["maxOutputTokens"] >= 500


def test_thought_parts_are_skipped(settings, monkeypatch):
    settings(gemini_api_key=KEY)
    d = reply()
    d["candidates"][0]["content"]["parts"].insert(0, {"text": "thinking...", "thought": True})
    monkeypatch.setattr(providers.httpx, "post", FakePost(d))
    text, _ = providers.gemini_chat([{"role": "user", "content": "x"}], {}, "m", 5, 10)
    assert text == body()


@pytest.mark.parametrize("data, exc, msg", [
    (reply(finish="MAX_TOKENS"), providers.Truncated, "truncated"),
    (reply(finish="SAFETY"), providers.LLMError, "SAFETY"),
    ({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}, providers.LLMError, "blocked"),
    ({"candidates": []}, providers.LLMError, "no candidates"),
    (reply(text=" "), providers.LLMError, "empty"),
    ((400, {"error": {"message": "bad schema"}}), providers.LLMError, "HTTP 400"),
    (httpx.ReadTimeout("slow"), providers.LLMError, "timeout"),
    (httpx.ConnectError("dns"), providers.LLMError, "gemini error"),
])
def test_gemini_errors(settings, monkeypatch, data, exc, msg):
    settings(gemini_api_key=KEY)
    monkeypatch.setattr(providers.httpx, "post", FakePost(data))
    with pytest.raises(exc, match=msg) as ei:
        providers.gemini_chat([{"role": "user", "content": "x"}], {}, "m", 5, 10)
    assert KEY not in str(ei.value)


def test_draft_note_gemini_retry_then_valid(settings, monkeypatch):
    settings(llm_provider="gemini", gemini_api_key=KEY, gemini_model="gemini-test")
    fake = FakePost(reply(text=body("PLUS-2025-99.9")), reply())
    monkeypatch.setattr(providers.httpx, "post", fake)
    r = draft_note(FS, CLAUSES, None)
    assert r.valid and r.generated_by == "llm" and r.llm_model == "gemini-test"
    second = fake.calls[1]["json"]["contents"]
    assert second[-2]["role"] == "model" and "PLUS-2025-99.9" in second[-1]["parts"][0]["text"]


def test_draft_note_gemini_two_failures_then_template(settings, monkeypatch):
    settings(llm_provider="gemini", gemini_api_key=KEY)
    monkeypatch.setattr(providers.httpx, "post", FakePost((503, {"error": {}}), httpx.ReadTimeout("slow")))
    r = draft_note(FS, CLAUSES, None)
    assert not r.valid and r.generated_by == "template"
    assert "timeout" in r.invalid_reason and KEY not in r.invalid_reason
