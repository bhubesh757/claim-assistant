from __future__ import annotations

from typing import Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app import storage
from app.auth import current_user
from app.config import get_settings
from app.contracts import ClaimStatus, DraftBody
from app.db import connection
from app.images import ImageError, clean_image
from app.worker.pipeline import add_event

router = APIRouter(dependencies=[Depends(current_user)])

DECIDABLE = (ClaimStatus.DRAFT.value, ClaimStatus.NEEDS_REVIEW.value)
RETRYABLE = (ClaimStatus.FAILED.value, ClaimStatus.NEEDS_REVIEW.value)


def claim_detail(conn: psycopg.Connection, claim_id: UUID) -> dict | None:
    c = conn.execute("SELECT id, policy_no, policy_version, status, status_reason, description, created_at, "
                     "updated_at, processed_at FROM claims WHERE id = %s", (claim_id,)).fetchone()
    if c is None:
        return None
    c["photos"] = [
        {"id": p["id"], "url": f"/claims/{claim_id}/photos/{p['id']}", "width": p["width"], "height": p["height"]}
        for p in conn.execute("SELECT id, width, height FROM photos WHERE claim_id = %s ORDER BY created_at, id",
                              (claim_id,)).fetchall()
    ]
    c["findings"] = conn.execute(
        "SELECT id, photo_id, damage_class, round(score::numeric, 4)::float AS score, severity, bbox, model_version "
        "FROM findings WHERE claim_id = %s ORDER BY created_at, id", (claim_id,)).fetchall()
    draft = conn.execute(
        "SELECT id, body, clause_ids, retrieved_ids, generated_by, model_version, prompt_version, llm_model, "
        "latency_ms, created_at FROM drafts WHERE claim_id = %s ORDER BY created_at DESC LIMIT 1",
        (claim_id,)).fetchone()
    c["draft"] = draft
    c["clauses"] = []
    if draft and draft["retrieved_ids"]:
        c["clauses"] = conn.execute(
            "SELECT id, section, title, body FROM policy_clauses WHERE id = ANY(%(ids)s) "
            "ORDER BY array_position(%(ids)s::text[], id)", {"ids": draft["retrieved_ids"]}).fetchall()
    c["decision"] = conn.execute(
        "SELECT d.action, d.edits, d.note, u.email AS user_email, d.at FROM decisions d "
        "JOIN users u ON u.id = d.user_id WHERE d.claim_id = %s", (claim_id,)).fetchone()
    c["events"] = conn.execute("SELECT stage, detail, duration_ms, at FROM claim_events WHERE claim_id = %s "
                               "ORDER BY at, id", (claim_id,)).fetchall()
    return c


@router.post("/claims", status_code=202)
def create_claim(
    policy_no: str = Form(..., min_length=1, max_length=64),
    description: str | None = Form(None, max_length=4000),
    photos: list[UploadFile] = File(...),
    user: dict = Depends(current_user),
) -> dict:
    s = get_settings()
    if len(photos) > s.max_photos:
        raise HTTPException(400, f"too many photos: at most {s.max_photos}")
    with connection() as conn:
        policy = conn.execute("SELECT policy_no, policy_version FROM policies WHERE policy_no = %s",
                              (policy_no.strip(),)).fetchone()
    if policy is None:
        raise HTTPException(404, "unknown policy number")

    limit = s.max_upload_mb * 1024 * 1024
    images, seen = [], set()
    for f in photos:
        raw = f.file.read(limit + 1)
        name = (f.filename or "photo")[:100]
        if len(raw) > limit:
            raise HTTPException(413, f"{name}: larger than {s.max_upload_mb} MB")
        try:
            img = clean_image(raw)
        except ImageError as e:
            raise HTTPException(400, f"{name}: {e}")
        if img.sha256 not in seen:      # the same photo twice in one upload is stored once
            seen.add(img.sha256)
            images.append(img)

    claim_id, keys = uuid4(), []
    try:
        with connection() as conn:
            conn.execute("INSERT INTO claims(id, policy_no, policy_version, description, created_by) "
                         "VALUES (%s, %s, %s, %s, %s)",
                         (claim_id, policy["policy_no"], policy["policy_version"],
                          (description or "").strip() or None, user["id"]))
            for img in images:
                photo_id = uuid4()
                key = storage.photo_key(claim_id, photo_id)
                storage.save(key, img.data)
                keys.append(key)
                conn.execute("INSERT INTO photos(id, claim_id, storage_key, sha256, content_type, width, height) "
                             "VALUES (%s, %s, %s, %s, 'image/jpeg', %s, %s)",
                             (photo_id, claim_id, key, img.sha256, img.width, img.height))
            conn.execute("INSERT INTO jobs(claim_id) VALUES (%s)", (claim_id,))
            add_event(conn, claim_id, "received", {"photos": len(images), "user_id": str(user["id"])})
    except Exception:
        for key in keys:
            storage.delete(key)
        raise
    return {"id": claim_id, "status": ClaimStatus.RECEIVED.value}


@router.get("/claims")
def list_claims(status: str | None = None, limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    status = status or None
    if status and status not in ClaimStatus.__members__:
        raise HTTPException(422, f"unknown status {status[:40]}")
    with connection() as conn:
        return conn.execute(
            "SELECT c.id, c.policy_no, c.status, c.status_reason, c.created_at, c.updated_at, "
            " (SELECT count(*) FROM photos p WHERE p.claim_id = c.id)::int AS photo_count, "
            " (SELECT count(*) FROM findings f WHERE f.claim_id = c.id)::int AS finding_count "
            "FROM claims c WHERE (%(status)s::text IS NULL OR c.status = %(status)s) "
            "ORDER BY c.created_at DESC LIMIT %(limit)s", {"status": status, "limit": limit}).fetchall()


@router.get("/claims/{claim_id}")
def get_claim(claim_id: UUID) -> dict:
    with connection() as conn:
        detail = claim_detail(conn, claim_id)
    if detail is None:
        raise HTTPException(404, "claim not found")
    return detail


@router.get("/claims/{claim_id}/photos/{photo_id}")
def get_photo(claim_id: UUID, photo_id: UUID) -> FileResponse:
    with connection() as conn:
        row = conn.execute("SELECT storage_key FROM photos WHERE id = %s AND claim_id = %s",
                           (photo_id, claim_id)).fetchone()
    if row is None:
        raise HTTPException(404, "photo not found")
    path = storage.path_for(row["storage_key"])
    if not path.is_file():
        raise HTTPException(404, "photo file missing")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class DecisionIn(BaseModel):
    action: Literal["approve", "edit", "reject"]
    edits: DraftBody | None = None
    note: str | None = Field(None, max_length=4000)

    @model_validator(mode="after")
    def _edits_for_edit(self) -> DecisionIn:
        if self.action == "edit" and self.edits is None:
            raise ValueError("edits is required when action is 'edit'")
        return self


@router.post("/claims/{claim_id}/decision")
def decide(claim_id: UUID, body: DecisionIn, user: dict = Depends(current_user)) -> dict:
    with connection() as conn:
        claim = conn.execute("SELECT status FROM claims WHERE id = %s FOR UPDATE", (claim_id,)).fetchone()
        if claim is None:
            raise HTTPException(404, "claim not found")
        decided = conn.execute("SELECT 1 FROM decisions WHERE claim_id = %s", (claim_id,)).fetchone()
        if decided or claim["status"] not in DECIDABLE:
            raise HTTPException(409, f"claim cannot be decided (status {claim['status']}"
                                     f"{', already decided' if decided else ''})")
        draft = conn.execute("SELECT id FROM drafts WHERE claim_id = %s ORDER BY created_at DESC LIMIT 1",
                             (claim_id,)).fetchone()
        edits = Jsonb(body.edits.model_dump(mode="json")) if body.action == "edit" else None
        conn.execute("INSERT INTO decisions(claim_id, draft_id, action, edits, note, user_id) "
                     "VALUES (%s, %s, %s, %s, %s, %s)",
                     (claim_id, draft["id"] if draft else None, body.action, edits, body.note, user["id"]))
        new_status = ClaimStatus.REJECTED if body.action == "reject" else ClaimStatus.APPROVED
        conn.execute("UPDATE claims SET status = %s, status_reason = NULL, updated_at = now() WHERE id = %s",
                     (new_status.value, claim_id))
        add_event(conn, claim_id, "decision", {"action": body.action, "user_id": str(user["id"])})
        return claim_detail(conn, claim_id)


@router.post("/claims/{claim_id}/retry", status_code=202)
def retry(claim_id: UUID, user: dict = Depends(current_user)):
    with connection() as conn:
        claim = conn.execute("SELECT status FROM claims WHERE id = %s FOR UPDATE", (claim_id,)).fetchone()
        if claim is None:
            raise HTTPException(404, "claim not found")
        if claim["status"] not in RETRYABLE:
            raise HTTPException(409, f"only FAILED or NEEDS_REVIEW claims can be retried (status {claim['status']})")
        n = conn.execute("UPDATE jobs SET status = 'queued', attempts = 0, run_after = now(), locked_at = NULL, "
                         "last_error = NULL, updated_at = now() WHERE claim_id = %s", (claim_id,)).rowcount
        if n == 0:
            conn.execute("INSERT INTO jobs(claim_id) VALUES (%s)", (claim_id,))
        conn.execute("UPDATE claims SET status = 'RECEIVED', status_reason = NULL, updated_at = now() WHERE id = %s",
                     (claim_id,))
        add_event(conn, claim_id, "retry", {"from_status": claim["status"], "user_id": str(user["id"])})
    return JSONResponse(status_code=202, content={"id": str(claim_id), "status": ClaimStatus.RECEIVED.value})
