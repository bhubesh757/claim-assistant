from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app import db
from app.auth import current_user

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@router.get("/readyz")
def readyz():
    try:
        with db.get_pool().connection(timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as e:  # any DB problem means not ready
        log.warning("readyz: database not reachable: %s", type(e).__name__)
        return JSONResponse(status_code=503, content={"status": "unavailable", "db": False})
    return {"status": "ok", "db": True}


@router.get("/metrics/summary", dependencies=[Depends(current_user)])
def metrics_summary() -> dict:
    with db.connection() as conn:
        by_status = {r["status"]: r["n"] for r in
                     conn.execute("SELECT status, count(*)::int AS n FROM claims GROUP BY status").fetchall()}
        q = conn.execute(
            "SELECT count(*) FILTER (WHERE status = 'queued')::int AS depth,"
            " coalesce(extract(epoch FROM now() - min(created_at) FILTER (WHERE status = 'queued')), 0)::float AS oldest,"
            " count(*) FILTER (WHERE status = 'dead')::int AS dead FROM jobs").fetchone()
        avg = conn.execute("SELECT coalesce(avg(extract(epoch FROM processed_at - created_at) * 1000), 0)::int AS ms "
                           "FROM claims WHERE processed_at IS NOT NULL").fetchone()
    return {"claims_by_status": by_status, "queue_depth": q["depth"], "oldest_queued_s": round(q["oldest"], 1),
            "dead_jobs": q["dead"], "avg_processing_ms": avg["ms"]}
