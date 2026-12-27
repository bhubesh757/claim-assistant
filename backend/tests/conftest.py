"""Backend test fixtures. Uses TEST_DATABASE_URL_BACKEND (env or backend/.env) and truncates it before each test."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import types
from pathlib import Path

import pytest
from pydantic_settings import BaseSettings, SettingsConfigDict


class _TestEnv(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(Path(__file__).resolve().parent.parent / ".env"), extra="ignore")
    test_database_url_backend: str | None = None


TEST_DB_URL = _TestEnv().test_database_url_backend
if not TEST_DB_URL:
    raise RuntimeError("set TEST_DATABASE_URL_BACKEND (env or backend/.env) to run the backend tests")
if "test" not in TEST_DB_URL.rsplit("/", 1)[-1]:
    raise RuntimeError("TEST_DATABASE_URL_BACKEND must point at a *test* database (it gets truncated)")

# Must happen before app.config.get_settings() is first called (it is cached).
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="claimassist-test-")
os.environ["JWT_SECRET"] = "test-secret-not-for-prod-0123456789abcdef"
os.environ.pop("DEMO_PASSWORD", None)

import bcrypt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.contracts import Clause, DraftBody, DraftItem, DraftResult  # noqa: E402

get_settings.cache_clear()
TEST_EMAIL = "tester@example.test"
TEST_PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    with db.connect(TEST_DB_URL) as c:
        db.migrate(c)
    yield


@pytest.fixture(autouse=True)
def clean_db(_migrated):
    with db.connect(TEST_DB_URL) as c:
        db.reset_for_tests(c)
        db.seed(c)
        c.execute("INSERT INTO users(email, password_hash, role) VALUES (%s, %s, 'adjuster')",
                  (TEST_EMAIL, bcrypt.hashpw(TEST_PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()))
        c.execute("INSERT INTO policy_clauses(id, policy_version, section, title, body) VALUES "
                  "('STD-2025-4.1', 'STD-2025', '4.1', 'Accidental damage', 'Dents and scratches are covered.'), "
                  "('STD-2025-6.1', 'STD-2025', '6.1', 'Wear and tear', 'Gradual wear is excluded.')")
        c.commit()
    yield


@pytest.fixture
def conn():
    c = db.connect(TEST_DB_URL)
    yield c
    c.close()


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def token(client) -> str:
    r = client.post("/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def auth(token) -> dict:
    return {"Authorization": f"Bearer {token}"}


def make_image(fmt: str = "JPEG", size=(640, 480), blank: bool = False, seed: int = 0) -> bytes:
    """A noisy (non-uniform) image by default; blank=True gives a flat grey image."""
    if blank:
        img = Image.new("RGB", size, (128, 128, 128))
    else:
        img = Image.effect_noise(size, 60 + seed).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def upload(client, auth, policy_no="POL-1001", photos=None, description="Rear bumper hit in car park"):
    photos = photos if photos is not None else [make_image()]
    files = [("photos", (f"p{i}.jpg", data, "image/jpeg")) for i, data in enumerate(photos)]
    return client.post("/claims", headers=auth, data={"policy_no": policy_no, "description": description},
                       files=files)


# ---- fakes for app.rag / app.llm (owned by another agent; never called for real in these tests) ----

CLAUSES = [
    Clause(id="STD-2025-4.1", policy_version="STD-2025", section="4.1", title="Accidental damage",
           body="Dents and scratches are covered.", score=0.9),
    Clause(id="STD-2025-6.1", policy_version="STD-2025", section="6.1", title="Wear and tear",
           body="Gradual wear is excluded.", score=0.4),
]


def fake_draft(findings, clauses, description, valid=True) -> DraftResult:
    items = [DraftItem(finding_id=f.id, damage_class=f.damage_class, severity=f.severity,
                       assessment=f"{f.severity} {f.damage_class}", clause_ids=["STD-2025-4.1"], coverage="covered")
             for f in findings]
    return DraftResult(body=DraftBody(summary="Accidental damage found.", items=items, recommendation="Pay repair."),
                       clause_ids=["STD-2025-4.1"], retrieved_ids=[c.id for c in clauses],
                       generated_by="llm" if valid else "template", prompt_version="test-p1", llm_model="fake-llm",
                       latency_ms=12, valid=valid, invalid_reason=None if valid else "cited unknown clause")


@pytest.fixture
def fake_ai(monkeypatch):
    """Install fake app.rag and app.llm modules. Returns a dict to tweak behaviour per test."""
    state = {"valid": True, "raise": None, "calls": 0}

    def retrieve(conn, findings, policy_version, k=5):
        state["calls"] += 1
        if state["raise"]:
            raise state["raise"]
        return CLAUSES[:k]

    def draft_note(findings, clauses, description):
        return fake_draft(findings, clauses, description, valid=state["valid"])

    monkeypatch.setitem(sys.modules, "app.rag", types.SimpleNamespace(retrieve=retrieve))
    monkeypatch.setitem(sys.modules, "app.llm", types.SimpleNamespace(draft_note=draft_note))
    return state


class FixedVision:
    """Vision fake with fixed detections (score controls the low-confidence path)."""
    version = "fixed-test"

    def __init__(self, score: float = 0.9):
        self.score = score

    def detect(self, image_bytes: bytes):
        from app.contracts import BBox, Detection
        return [Detection(damage_class="dent", score=self.score, severity="moderate",
                          bbox=BBox(x=0.1, y=0.2, w=0.3, h=0.2))]


@pytest.fixture
def fixed_vision(monkeypatch):
    def use(score: float = 0.9):
        from app import vision
        monkeypatch.setattr(vision, "get_vision_model", lambda: FixedVision(score))
    return use

