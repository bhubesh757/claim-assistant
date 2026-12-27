"""Postgres job queue: claim with FOR UPDATE SKIP LOCKED, retry with backoff, dead-letter -> claim FAILED."""
from __future__ import annotations

import logging
import signal
import threading

import psycopg

from app.config import get_settings
from app.db import connect
from app.worker.pipeline import add_event, process_claim

log = logging.getLogger(__name__)
BACKOFF_S = 30


def claim_next_job(conn: psycopg.Connection) -> dict | None:
    job = conn.execute("SELECT id, claim_id, attempts FROM jobs WHERE status = 'queued' AND run_after <= now() "
                       "ORDER BY run_after, id LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
    if job:
        conn.execute("UPDATE jobs SET status = 'running', locked_at = now(), updated_at = now() WHERE id = %s",
                     (job["id"],))
    conn.commit()
    return job


def _dead_letter(conn: psycopg.Connection, job_id: int, claim_id, attempts: int, error: str) -> None:
    conn.execute("UPDATE jobs SET status = 'dead', attempts = %s, locked_at = NULL, last_error = %s, "
                 "updated_at = now() WHERE id = %s", (attempts, error, job_id))
    conn.execute("UPDATE claims SET status = 'FAILED', status_reason = %s, processed_at = now(), updated_at = now() "
                 "WHERE id = %s", (f"Processing failed after {attempts} attempts: {error}"[:500], claim_id))


def fail_job(conn: psycopg.Connection, job: dict, err: BaseException) -> None:
    attempts = job["attempts"] + 1
    error = f"{type(err).__name__}: {err}"[:1000]
    will_retry = attempts < get_settings().job_max_attempts
    if will_retry:
        conn.execute("UPDATE jobs SET status = 'queued', attempts = %s, locked_at = NULL, last_error = %s, "
                     "run_after = now() + make_interval(secs => %s), updated_at = now() WHERE id = %s",
                     (attempts, error, BACKOFF_S * attempts, job["id"]))
        conn.execute("UPDATE claims SET status_reason = %s, updated_at = now() WHERE id = %s",
                     (f"Retrying after an error (attempt {attempts})", job["claim_id"]))
    else:
        _dead_letter(conn, job["id"], job["claim_id"], attempts, error)
    add_event(conn, job["claim_id"], "error", {"error": error, "attempt": attempts, "will_retry": will_retry})
    conn.commit()


def requeue_stale(conn: psycopg.Connection) -> int:
    """Jobs left 'running' past the lock timeout (worker died) go back to the queue, counting as an attempt."""
    s = get_settings()
    rows = conn.execute("UPDATE jobs SET status = 'queued', attempts = attempts + 1, locked_at = NULL, "
                        "run_after = now(), last_error = 'lock timeout: worker stopped mid-job', updated_at = now() "
                        "WHERE status = 'running' AND locked_at < now() - make_interval(secs => %s) "
                        "RETURNING id, claim_id, attempts", (s.job_lock_timeout_s,)).fetchall()
    for r in rows:
        log.warning("re-queued stale job %s (claim %s)", r["id"], r["claim_id"])
        if r["attempts"] >= s.job_max_attempts:
            _dead_letter(conn, r["id"], r["claim_id"], r["attempts"], "lock timeout: worker stopped mid-job")
    conn.commit()
    return len(rows)


def run_once(conn: psycopg.Connection) -> bool:
    """Process at most one ready job. Returns True if a job was taken."""
    job = claim_next_job(conn)
    if job is None:
        return False
    log.info("job %s: claim %s (attempt %s)", job["id"], job["claim_id"], job["attempts"] + 1)
    try:
        status = process_claim(conn, job["claim_id"])
        conn.execute("UPDATE jobs SET status = 'done', locked_at = NULL, last_error = NULL, updated_at = now() "
                     "WHERE id = %s", (job["id"],))
        conn.commit()
        log.info("job %s: claim %s -> %s", job["id"], job["claim_id"], status)
    except Exception as e:
        log.exception("job %s failed", job["id"])
        conn.rollback()
        fail_job(conn, job, e)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    s = get_settings()
    stop = threading.Event()

    def _stop(signum, _frame):
        log.info("signal %s: finishing the current job, then exiting", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("worker started (poll %.1fs, max attempts %s)", s.job_poll_seconds, s.job_max_attempts)
    conn = None
    while not stop.is_set():
        try:
            if conn is None or conn.closed:
                conn = connect()
            requeue_stale(conn)
            worked = run_once(conn)
        except psycopg.OperationalError as e:
            log.warning("database unavailable (%s); reconnecting in 5s", type(e).__name__)
            if conn is not None:
                conn.close()
            conn = None
            stop.wait(5)
            continue
        if not worked:
            stop.wait(s.job_poll_seconds)
    if conn is not None:
        conn.close()
    log.info("worker stopped")
