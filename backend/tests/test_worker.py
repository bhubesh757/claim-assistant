from __future__ import annotations

from uuid import UUID

import pytest
from conftest import make_image, upload

from app.config import get_settings
from app.vision.stub import StubVisionModel
from app.worker import process_claim, run_once


def _new_claim(client, auth, **kw) -> UUID:
    r = upload(client, auth, **kw)
    assert r.status_code == 202, r.text
    return UUID(r.json()["id"])


def test_happy_path_draft(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.9)
    claim_id = _new_claim(client, auth)
    assert process_claim(conn, claim_id) == "DRAFT"

    d = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert d["status"] == "DRAFT" and d["status_reason"] is None and d["processed_at"]
    assert len(d["findings"]) == 1
    f = d["findings"][0]
    assert f["damage_class"] == "dent" and f["score"] == 0.9 and f["model_version"] == "fixed-test"
    assert f["bbox"] == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2}
    draft = d["draft"]
    assert draft["generated_by"] == "llm" and draft["model_version"] == "fixed-test"
    assert draft["prompt_version"] == "test-p1" and draft["llm_model"] == "fake-llm"
    assert draft["clause_ids"] == ["STD-2025-4.1"]
    assert draft["retrieved_ids"] == ["STD-2025-4.1", "STD-2025-6.1"]
    assert draft["body"]["items"][0]["finding_id"] == f["id"]
    assert [c["id"] for c in d["clauses"]] == ["STD-2025-4.1", "STD-2025-6.1"]
    assert set(d["clauses"][0]) == {"id", "section", "title", "body"}
    assert d["decision"] is None
    stages = [e["stage"] for e in d["events"]]
    assert stages == ["received", "processing", "vision", "retrieval", "draft", "done"]
    vision_ev = d["events"][2]
    assert vision_ev["duration_ms"] is not None and vision_ev["detail"]["findings"] == 1


def test_run_once_marks_job_done(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.9)
    claim_id = _new_claim(client, auth)
    assert run_once(conn) is True
    job = conn.execute("SELECT status, attempts FROM jobs WHERE claim_id = %s", (claim_id,)).fetchone()
    assert job["status"] == "done"
    assert run_once(conn) is False


def test_low_confidence_needs_review(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.3)
    claim_id = _new_claim(client, auth)
    assert process_claim(conn, claim_id) == "NEEDS_REVIEW"
    d = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert "low-confidence" in d["status_reason"] and d["draft"] is not None


def test_invalid_draft_needs_review(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.9)
    fake_ai["valid"] = False
    claim_id = _new_claim(client, auth)
    assert process_claim(conn, claim_id) == "NEEDS_REVIEW"
    d = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert "cited unknown clause" in d["status_reason"] and d["draft"]["generated_by"] == "template"


def test_blank_image_needs_photo(client, auth, conn, fake_ai):
    claim_id = _new_claim(client, auth, photos=[make_image(blank=True)])
    assert process_claim(conn, claim_id) == "NEEDS_PHOTO"
    d = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert d["status_reason"] and d["findings"] == [] and d["draft"] is None
    assert fake_ai["calls"] == 0     # no retrieval without findings


def test_exception_retries_then_failed(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.9)
    fake_ai["raise"] = RuntimeError("retriever exploded")
    claim_id = _new_claim(client, auth)
    max_attempts = get_settings().job_max_attempts

    for attempt in range(1, max_attempts):
        assert run_once(conn) is True
        job = conn.execute("SELECT status, attempts, last_error, run_after > now() AS later FROM jobs "
                           "WHERE claim_id = %s", (claim_id,)).fetchone()
        assert job["status"] == "queued" and job["attempts"] == attempt and job["later"]
        assert "retriever exploded" in job["last_error"]
        assert run_once(conn) is False                       # backoff: not ready yet
        conn.execute("UPDATE jobs SET run_after = now() WHERE claim_id = %s", (claim_id,))
        conn.commit()

    assert run_once(conn) is True
    job = conn.execute("SELECT status, attempts FROM jobs WHERE claim_id = %s", (claim_id,)).fetchone()
    assert job["status"] == "dead" and job["attempts"] == max_attempts
    d = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert d["status"] == "FAILED" and "retriever exploded" in d["status_reason"]
    assert [e["stage"] for e in d["events"]].count("error") == max_attempts
    # a retry attempt starts clean: findings were not duplicated across attempts
    assert len(d["findings"]) == 1


def test_retry_endpoint_requeues_failed_claim(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.9)
    claim_id = _new_claim(client, auth)
    assert client.post(f"/claims/{claim_id}/retry", headers=auth).status_code == 409   # RECEIVED
    conn.execute("UPDATE claims SET status = 'FAILED' WHERE id = %s", (claim_id,))
    conn.execute("UPDATE jobs SET status = 'dead', attempts = 3 WHERE claim_id = %s", (claim_id,))
    conn.commit()
    r = client.post(f"/claims/{claim_id}/retry", headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "RECEIVED"
    assert run_once(conn) is True
    assert client.get(f"/claims/{claim_id}", headers=auth).json()["status"] == "DRAFT"


def test_stale_running_job_is_requeued(client, auth, conn):
    from app.worker.queue import requeue_stale

    claim_id = _new_claim(client, auth)
    conn.execute("UPDATE jobs SET status = 'running', locked_at = now() - interval '2 hours' WHERE claim_id = %s",
                 (claim_id,))
    conn.commit()
    assert requeue_stale(conn) == 1
    job = conn.execute("SELECT status, attempts FROM jobs WHERE claim_id = %s", (claim_id,)).fetchone()
    assert job["status"] == "queued" and job["attempts"] == 1


def test_stub_vision_is_deterministic_and_labelled():
    m = StubVisionModel()
    assert m.version == "stub-0.1"
    img = make_image(seed=7)
    assert m.detect(img) == m.detect(img)
    assert m.detect(make_image(blank=True)) == []
    counts = {len(m.detect(make_image(size=(64, 64), seed=s))) for s in range(30)}
    assert counts <= {0, 1, 2, 3} and len(counts) > 1
    for s in range(30):
        for d in m.detect(make_image(size=(64, 64), seed=s)):
            assert d.bbox.x + d.bbox.w <= 1 and d.bbox.y + d.bbox.h <= 1


@pytest.mark.parametrize("action,expected", [("approve", "APPROVED"), ("reject", "REJECTED")])
def test_decision_approve_reject(client, auth, conn, fake_ai, fixed_vision, action, expected):
    fixed_vision(0.9)
    claim_id = _new_claim(client, auth)
    process_claim(conn, claim_id)
    r = client.post(f"/claims/{claim_id}/decision", headers=auth, json={"action": action, "note": "looks right"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == expected
    assert d["decision"]["action"] == action and d["decision"]["note"] == "looks right"
    assert d["decision"]["user_email"] and d["decision"]["edits"] is None
    assert d["events"][-1]["stage"] == "decision"
    again = client.post(f"/claims/{claim_id}/decision", headers=auth, json={"action": "approve"})
    assert again.status_code == 409


def test_decision_edit(client, auth, conn, fake_ai, fixed_vision):
    fixed_vision(0.3)                                   # NEEDS_REVIEW claims can be decided too
    claim_id = _new_claim(client, auth)
    assert process_claim(conn, claim_id) == "NEEDS_REVIEW"
    draft = client.get(f"/claims/{claim_id}", headers=auth).json()["draft"]["body"]
    assert client.post(f"/claims/{claim_id}/decision", headers=auth,
                       json={"action": "edit"}).status_code == 422          # edits required
    draft["summary"] = "Edited by adjuster."
    r = client.post(f"/claims/{claim_id}/decision", headers=auth, json={"action": "edit", "edits": draft})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED" and r.json()["decision"]["edits"]["summary"] == "Edited by adjuster."


def test_decision_409_when_not_ready(client, auth):
    claim_id = _new_claim(client, auth)                 # still RECEIVED
    r = client.post(f"/claims/{claim_id}/decision", headers=auth, json={"action": "approve"})
    assert r.status_code == 409
