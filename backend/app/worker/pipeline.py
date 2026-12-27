"""One claim through the pipeline: vision -> retrieval -> draft -> status. See docs/build-plan.md."""
from __future__ import annotations

import importlib
import logging
import time
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app import storage, vision
from app.contracts import BBox, ClaimStatus, Finding

log = logging.getLogger(__name__)
LOW_CONFIDENCE = 0.5
NO_DAMAGE_REASON = "No damage detected on any photo. Please add clearer or closer photos of the damage."


def add_event(conn: psycopg.Connection, claim_id: UUID, stage: str, detail: dict | None = None,
              duration_ms: int | None = None) -> None:
    conn.execute("INSERT INTO claim_events(claim_id, stage, detail, duration_ms) VALUES (%s, %s, %s, %s)",
                 (claim_id, stage, Jsonb(detail or {}), duration_ms))


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _finish(conn: psycopg.Connection, claim_id: UUID, status: ClaimStatus, reason: str | None) -> str:
    conn.execute("UPDATE claims SET status = %s, status_reason = %s, processed_at = now(), updated_at = now() "
                 "WHERE id = %s", (status.value, reason, claim_id))
    add_event(conn, claim_id, "done", {"status": status.value, "reason": reason})
    conn.commit()
    return status.value


def process_claim(conn: psycopg.Connection, claim_id: UUID) -> str:
    """Run the pipeline for one claim and return its new status. Raises on unexpected errors (caller retries)."""
    claim = conn.execute("SELECT status, policy_version, description FROM claims WHERE id = %s FOR UPDATE",
                         (claim_id,)).fetchone()
    if claim is None:
        conn.rollback()
        raise LookupError(f"claim {claim_id} not found")
    if claim["status"] not in (ClaimStatus.RECEIVED.value, ClaimStatus.PROCESSING.value):
        conn.rollback()
        log.info("claim %s already %s, skipping", claim_id, claim["status"])
        return claim["status"]

    # 1. processing. Earlier partial attempts are cleared so a retry starts clean (no decision exists yet).
    conn.execute("DELETE FROM drafts WHERE claim_id = %s", (claim_id,))
    conn.execute("DELETE FROM findings WHERE claim_id = %s", (claim_id,))
    conn.execute("UPDATE claims SET status = 'PROCESSING', status_reason = NULL, updated_at = now() WHERE id = %s",
                 (claim_id,))
    add_event(conn, claim_id, "processing")
    conn.commit()

    # 2. vision
    model = vision.get_vision_model()
    t = time.perf_counter()
    photos = conn.execute("SELECT id, storage_key FROM photos WHERE claim_id = %s ORDER BY created_at, id",
                          (claim_id,)).fetchall()
    findings: list[Finding] = []
    for p in photos:
        for d in model.detect(storage.load(p["storage_key"])):
            bbox = d.bbox.model_dump()
            row = conn.execute(
                "INSERT INTO findings(claim_id, photo_id, damage_class, score, severity, bbox, model_version) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (claim_id, p["id"], d.damage_class, d.score, d.severity, Jsonb(bbox), model.version)).fetchone()
            findings.append(Finding(id=row["id"], photo_id=p["id"], damage_class=d.damage_class, score=d.score,
                                    severity=d.severity, bbox=BBox(**bbox), model_version=model.version))
    low = [f for f in findings if f.score < LOW_CONFIDENCE]
    add_event(conn, claim_id, "vision", {"model_version": model.version, "photos": len(photos),
                                         "findings": len(findings), "low_confidence": len(low)}, _ms(t))
    conn.commit()
    if not findings:
        return _finish(conn, claim_id, ClaimStatus.NEEDS_PHOTO, NO_DAMAGE_REASON)

    # 3. retrieval (app.rag / app.llm are imported here so the API never loads them)
    rag = importlib.import_module("app.rag")
    llm = importlib.import_module("app.llm")
    t = time.perf_counter()
    clauses = rag.retrieve(conn, findings, claim["policy_version"], k=5)
    add_event(conn, claim_id, "retrieval", {"policy_version": claim["policy_version"],
                                            "clause_ids": [c.id for c in clauses]}, _ms(t))
    conn.commit()

    # 4. draft
    t = time.perf_counter()
    result = llm.draft_note(findings, clauses, claim["description"])
    add_event(conn, claim_id, "draft", {"generated_by": result.generated_by, "llm_model": result.llm_model,
                                        "prompt_version": result.prompt_version, "latency_ms": result.latency_ms,
                                        "valid": result.valid, "invalid_reason": result.invalid_reason}, _ms(t))

    # 5. store draft and set status
    conn.execute(
        "INSERT INTO drafts(claim_id, body, clause_ids, retrieved_ids, generated_by, model_version, prompt_version, "
        "llm_model, latency_ms) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (claim_id, model_version, prompt_version) DO NOTHING",
        (claim_id, Jsonb(result.body.model_dump(mode="json")), result.clause_ids, result.retrieved_ids,
         result.generated_by, model.version, result.prompt_version, result.llm_model, result.latency_ms))
    reasons = []
    if low:
        reasons.append(f"{len(low)} low-confidence detection(s) (score < {LOW_CONFIDENCE})")
    if not result.valid:
        reasons.append(f"draft failed validation: {result.invalid_reason or 'unknown reason'}")
    if reasons:
        return _finish(conn, claim_id, ClaimStatus.NEEDS_REVIEW, "; ".join(reasons))
    return _finish(conn, claim_id, ClaimStatus.DRAFT, None)
