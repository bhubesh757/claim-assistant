"""draft_note: LLM draft with validation, one bounded retry, then a template fallback. Never raises for LLM problems."""
from __future__ import annotations

import logging
import time

from app.config import get_settings
from app.contracts import Clause, DraftBody, DraftResult, Finding
from app.llm import providers
from app.llm.prompt import PROMPT_VERSION, RETRY, build_messages, draft_schema
from app.llm.template import template_draft
from app.llm.validate import DraftInvalid, validate_draft

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2


def _result(body: DraftBody, clauses: list[Clause], t0: float, *, generated_by: str, llm_model: str | None,
            valid: bool, reason: str | None = None) -> DraftResult:
    cited = list(dict.fromkeys(cid for it in body.items for cid in it.clause_ids))
    return DraftResult(body=body, clause_ids=cited, retrieved_ids=[c.id for c in clauses],
                       generated_by=generated_by, prompt_version=PROMPT_VERSION, llm_model=llm_model,
                       latency_ms=int((time.monotonic() - t0) * 1000), valid=valid, invalid_reason=reason)


def _template(findings: list[Finding], clauses: list[Clause], t0: float, reason: str | None) -> DraftResult:
    body = template_draft(findings, clauses)
    if reason is None:  # template chosen on purpose: valid if it passes the same checks as an LLM draft
        try:
            validate_draft(body.model_dump(mode="json"), findings, clauses)
        except DraftInvalid as e:
            reason = f"template: {e}"
    return _result(body, clauses, t0, generated_by="template", llm_model=None,
                   valid=reason is None, reason=reason)


def draft_note(findings: list[Finding], clauses: list[Clause], claim_description: str | None) -> DraftResult:
    t0 = time.monotonic()
    s = get_settings()
    provider = s.llm_provider
    if provider == "template":
        return _template(findings, clauses, t0, None)
    if not findings:
        return _template(findings, clauses, t0, "no findings to draft")
    if not clauses:
        return _template(findings, clauses, t0, "no policy clauses retrieved")
    if provider == "gemini":
        if not s.gemini_api_key:
            return _template(findings, clauses, t0, "gemini key not configured")
        chat, model = providers.gemini_chat, s.gemini_model
    elif provider == "ollama":
        chat, model = providers.ollama_chat, s.llm_model
    elif provider == "anthropic" and providers.anthropic_available():
        chat, model = providers.anthropic_chat, s.anthropic_model
    else:
        return _template(findings, clauses, t0, f"llm provider {provider!r} unavailable")

    messages = build_messages(findings, clauses, claim_description)
    schema = draft_schema(findings, clauses)
    num_predict = 400 + 250 * len(findings)
    error = "unknown"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        ta = time.monotonic()
        try:
            content, meta = chat(messages, schema, model, s.llm_timeout_s, num_predict)
        except providers.Truncated as e:
            error, num_predict = str(e), num_predict * 2
        except providers.LLMError as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001 - an unexpected provider bug must not fail the claim
            error = f"unexpected {type(e).__name__}: {e}"
        else:
            try:
                body = validate_draft(content, findings, clauses)
            except DraftInvalid as e:
                error = f"invalid: {e}"
                messages = messages + [{"role": "assistant", "content": content[:4000]},
                                       {"role": "user", "content": RETRY.format(reason=e)}]
            else:
                log.info("draft ok provider=%s model=%s prompt=%s attempt=%d in_tok=%s out_tok=%s ms=%d",
                         provider, model, PROMPT_VERSION, attempt, meta.get("prompt_tokens"),
                         meta.get("output_tokens"), (time.monotonic() - ta) * 1000)
                return _result(body, clauses, t0, generated_by="llm", llm_model=model, valid=True)
        log.warning("draft attempt %d/%d failed provider=%s model=%s prompt=%s ms=%d: %s", attempt,
                    MAX_ATTEMPTS, provider, model, PROMPT_VERSION, (time.monotonic() - ta) * 1000, error)
    return _template(findings, clauses, t0, f"{provider}/{model} failed after {MAX_ATTEMPTS} attempts: {error}")
