from __future__ import annotations

import io

from conftest import TEST_EMAIL, TEST_PASSWORD, make_image, upload
from PIL import Image

from app import db
from app.config import get_settings


def test_login_ok_and_me(client):
    r = client.post("/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == TEST_EMAIL and body["user"]["role"] == "adjuster"
    me = client.get("/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json() == body["user"]


def test_login_bad_password_and_unknown_user(client):
    assert client.post("/auth/login", json={"email": TEST_EMAIL, "password": "nope"}).status_code == 401
    r = client.post("/auth/login", json={"email": "ghost@example.test", "password": "x"})
    assert r.status_code == 401 and "detail" in r.json()


def test_protected_routes_need_token(client):
    assert client.get("/claims").status_code == 401
    assert client.get("/policies").status_code == 401
    assert client.get("/metrics/summary").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


def test_policies(client, auth):
    r = client.get("/policies", headers=auth)
    assert r.status_code == 200
    rows = r.json()
    assert {p["policy_no"] for p in rows} >= {"POL-1001", "POL-2001"}
    assert set(rows[0]) == {"policy_no", "policy_version", "holder_name", "vehicle"}


def test_create_claim_stores_clean_jpeg_and_queues_job(client, auth, conn):
    big = Image.effect_noise((2400, 1200), 50).convert("RGB")
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"   # Make
    buf = io.BytesIO()
    big.save(buf, format="PNG", exif=exif)
    r = upload(client, auth, photos=[buf.getvalue(), make_image("WEBP", seed=3)])
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "RECEIVED"
    claim_id = r.json()["id"]

    assert conn.execute("SELECT count(*) AS n FROM jobs WHERE claim_id = %s AND status = 'queued'",
                        (claim_id,)).fetchone()["n"] == 1
    detail = client.get(f"/claims/{claim_id}", headers=auth).json()
    assert detail["status"] == "RECEIVED" and detail["policy_version"] == "STD-2025"
    assert len(detail["photos"]) == 2
    first = detail["photos"][0]
    assert max(first["width"], first["height"]) <= 1600

    img_resp = client.get(first["url"], headers=auth)
    assert img_resp.status_code == 200 and img_resp.headers["content-type"] == "image/jpeg"
    stored = Image.open(io.BytesIO(img_resp.content))
    assert stored.format == "JPEG" and not stored.getexif()
    assert client.get(first["url"]).status_code == 401
    assert [e["stage"] for e in detail["events"]] == ["received"]


def test_upload_rejects_non_image(client, auth):
    r = upload(client, auth, photos=[b"%PDF-1.4 definitely not an image"])
    assert r.status_code == 400 and "not a readable image" in r.json()["detail"]


def test_upload_rejects_unsupported_format(client, auth):
    r = upload(client, auth, photos=[make_image("GIF")])
    assert r.status_code == 400 and "unsupported" in r.json()["detail"]


def test_upload_rejects_too_many(client, auth):
    n = get_settings().max_photos + 1
    r = upload(client, auth, photos=[make_image(size=(32, 32), seed=i) for i in range(n)])
    assert r.status_code == 400 and "too many" in r.json()["detail"]


def test_upload_rejects_too_large(client, auth, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert upload(client, auth).status_code == 413


def test_upload_unknown_policy(client, auth):
    r = upload(client, auth, policy_no="POL-9999")
    assert r.status_code == 404 and r.json()["detail"] == "unknown policy number"


def test_list_claims_and_filter(client, auth):
    a = upload(client, auth).json()["id"]
    r = client.get("/claims", headers=auth)
    assert r.status_code == 200
    rows = r.json()
    assert rows[0]["id"] == a and rows[0]["photo_count"] == 1 and rows[0]["finding_count"] == 0
    assert set(rows[0]) == {"id", "policy_no", "status", "status_reason", "created_at", "updated_at",
                            "photo_count", "finding_count"}
    assert client.get("/claims?status=DRAFT", headers=auth).json() == []
    assert len(client.get("/claims?status=", headers=auth).json()) == 1
    assert client.get("/claims?status=BOGUS", headers=auth).status_code == 422


def test_unknown_claim_404(client, auth):
    assert client.get("/claims/00000000-0000-0000-0000-000000000000", headers=auth).status_code == 404


def test_healthz_and_readyz(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    r = client.get("/readyz")
    assert r.status_code == 200 and r.json() == {"status": "ok", "db": True}


def test_readyz_503_when_db_down(client, monkeypatch):
    def broken_pool():
        raise ConnectionError("db down")
    monkeypatch.setattr(db, "get_pool", broken_pool)
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json()["db"] is False


def test_metrics_summary(client, auth):
    upload(client, auth)
    r = client.get("/metrics/summary", headers=auth)
    assert r.status_code == 200
    m = r.json()
    assert m["claims_by_status"] == {"RECEIVED": 1}
    assert m["queue_depth"] == 1 and m["dead_jobs"] == 0
    assert set(m) == {"claims_by_status", "queue_depth", "oldest_queued_s", "dead_jobs", "avg_processing_ms"}
