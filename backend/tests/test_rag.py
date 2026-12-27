"""RAG tests: parsing, RRF, ingest idempotency, hybrid search and the full-text fallback.

DB tests use TEST_DATABASE_URL_RAG (env or backend/.env) and run inside a transaction that is
rolled back, so a real ingest in that DB is left as it was. Embeddings are faked (no Ollama).
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

from app.contracts import BBox, Finding
from app.rag import search as rag_search
from app.rag.embed import DIM, EmbedError, embed_texts
from app.rag.ingest import ingest
from app.rag.parse import POLICIES_DIR, parse_dir, parse_markdown

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def _env(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip()
    return None


def fake_embed(texts: list[str], **_) -> list[list[float]]:
    """Deterministic bag-of-words vectors: texts sharing words are close in cosine."""
    out = []
    for t in texts:
        v = [0.0] * DIM
        for w in re.findall(r"[a-z]+", t.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    return out


def finding(cls: str, sev: str = "moderate", score: float = 0.9) -> Finding:
    return Finding(id=uuid.uuid4(), photo_id=uuid.uuid4(), damage_class=cls, score=score, severity=sev,
                   bbox=BBox(x=0.1, y=0.1, w=0.2, h=0.2), model_version="test")


SAMPLE = """> FICTIONAL.
# TEST-1: sample
Intro text that is not a clause.
## 1. Cover
### 1.1 Accidental damage
We cover dents
and scratches.
### 1.2 Excess
You pay 100 dollars.
## 2. Exclusions
### 2.1 Wear and tear
Rust is not covered.
"""


# ---------- parsing ----------

def test_parse_markdown_clauses():
    cl = parse_markdown(SAMPLE, "TEST-1")
    assert [c.id for c in cl] == ["TEST-1-1.1", "TEST-1-1.2", "TEST-1-2.1"]
    assert cl[0].title == "Accidental damage"
    assert cl[0].body == "We cover dents and scratches."
    assert cl[0].section == "1.1" and cl[0].policy_version == "TEST-1"


def test_parse_markdown_rejects_duplicates_and_empty_bodies():
    with pytest.raises(ValueError, match="duplicate"):
        parse_markdown("### 1.1 A\nx\n### 1.1 B\ny\n", "T")
    with pytest.raises(ValueError, match="no body"):
        parse_markdown("### 1.1 A\n\n### 1.2 B\ny\n", "T")


def test_real_policies_parse_and_are_labelled_fictional():
    clauses = parse_dir()
    by_version = {}
    for c in clauses:
        by_version.setdefault(c.policy_version, []).append(c)
    assert set(by_version) == {"STD-2025", "PLUS-2025"}
    assert all(20 <= len(v) <= 35 for v in by_version.values())
    for f in POLICIES_DIR.glob("*.md"):
        assert "FICTIONAL" in f.read_text().splitlines()[0]
    ids = {c.id for c in clauses}
    assert {"STD-2025-3.6", "STD-2025-4.1", "PLUS-2025-8.1", "PLUS-2025-8.2"} <= ids


# ---------- fusion / query building ----------

def test_rrf_fuses_rankings():
    fused = dict(rag_search.rrf([["a", "b", "c"], ["b", "c", "d"]], k=60))
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["a"] == pytest.approx(1 / 61)
    assert [i for i, _ in rag_search.rrf([["a", "b", "c"], ["b", "c", "d"]])][:2] == ["b", "c"]


def test_fts_query_is_or_and_maps_us_spelling():
    q = rag_search.fts_query("Flat tire on the windshield!")
    assert q == "flat or tyre or the or windscreen"


# ---------- embedding client (HTTP faked) ----------

def test_embed_texts_uses_prefix_and_checks_shape():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        import json
        body = json.loads(req.content)
        seen.update(body)
        return httpx.Response(200, json={"embeddings": [[0.0] * DIM for _ in body["input"]]})

    out = embed_texts(["dent"], kind="query", transport=httpx.MockTransport(handler))
    assert len(out) == 1 and len(out[0]) == DIM
    assert seen["input"] == ["search_query: dent"]

    bad = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[0.0] * 3]}))
    with pytest.raises(EmbedError):
        embed_texts(["x"], transport=bad)
    down = httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(EmbedError):
        embed_texts(["x"], transport=down)


@pytest.fixture(autouse=True)
def clean_db():
    """Override the backend conftest's autouse truncate: these tests do not use the backend DB."""
    yield


# ---------- DB ----------

@pytest.fixture
def conn():
    url = _env("TEST_DATABASE_URL_RAG")
    if not url:
        pytest.skip("TEST_DATABASE_URL_RAG not set")
    try:
        c = psycopg.connect(url, row_factory=dict_row, connect_timeout=5)
    except psycopg.OperationalError as e:
        pytest.skip(f"RAG test DB unreachable: {e.__class__.__name__}")
    from app.db import migrate
    migrate(c)
    c.execute("TRUNCATE policy_clauses")
    try:
        yield c
    finally:
        c.rollback()   # undo truncate + test ingests; the real ingest stays
        c.close()


@pytest.fixture
def ingested(conn, monkeypatch):
    ingest(conn, embed=fake_embed)
    monkeypatch.setattr(rag_search, "embed_texts", fake_embed)
    return conn


def _count(conn) -> int:
    return conn.execute("SELECT count(*) AS n FROM policy_clauses").fetchone()["n"]


def test_ingest_is_idempotent_and_deletes_removed(conn, tmp_path):
    first = ingest(conn, embed=fake_embed)
    n = _count(conn)
    assert first["upserted"] == n == len(parse_dir())
    second = ingest(conn, embed=fake_embed)
    assert second["deleted"] == 0 and _count(conn) == n

    (tmp_path / "TEST-1.md").write_text(SAMPLE)
    third = ingest(conn, policies_dir=tmp_path, embed=fake_embed)
    assert third["upserted"] == 3 and third["deleted"] == n
    rows = conn.execute("SELECT id, embedding IS NOT NULL AS has_vec FROM policy_clauses ORDER BY id").fetchall()
    assert [r["id"] for r in rows] == ["TEST-1-1.1", "TEST-1-1.2", "TEST-1-2.1"]
    assert all(r["has_vec"] for r in rows)


def test_retrieve_finds_class_clauses_within_version(ingested):
    got = rag_search.retrieve(ingested, [finding("tire_flat")], "STD-2025")
    ids = [c.id for c in got]
    assert "STD-2025-3.6" in ids[:5]
    assert all(c.policy_version == "STD-2025" for c in got)
    assert {"STD-2025-4.1", "STD-2025-6.3"} <= set(ids)      # general clauses appended
    assert len(ids) == len(set(ids)) <= 7
    plus = [c.id for c in rag_search.retrieve(ingested, [finding("glass_shatter", "severe")], "PLUS-2025")]
    assert {"PLUS-2025-3.4", "PLUS-2025-8.1"} & set(plus[:5])


def test_retrieve_caps_total_and_keeps_every_class(ingested):
    fs = [finding(c) for c in ("dent", "scratch", "crack", "glass_shatter", "lamp_broken", "tire_flat")]
    got = rag_search.retrieve(ingested, fs, "STD-2025")
    ids = [c.id for c in got]
    assert len(ids) == len(set(ids)) <= rag_search.MAX_TOTAL
    for any_of in ({"STD-2025-3.1"}, {"STD-2025-3.4", "STD-2025-4.2"}, {"STD-2025-3.5"},
                   {"STD-2025-3.6", "STD-2025-5.2"}):
        assert any_of & set(ids), any_of


def test_retrieve_unknown_version_and_no_findings(ingested):
    assert rag_search.retrieve(ingested, [finding("dent")], "NOPE-1") == []
    assert rag_search.retrieve(ingested, [], "STD-2025") == []


def test_retrieve_falls_back_to_full_text_when_embedding_fails(ingested, monkeypatch, caplog):
    def boom(*a, **k):
        raise EmbedError("connection refused")

    monkeypatch.setattr(rag_search, "embed_texts", boom)
    with caplog.at_level(logging.WARNING, logger="app.rag.search"):
        got = rag_search.retrieve(ingested, [finding("lamp_broken")], "STD-2025")
    assert "STD-2025-3.5" in [c.id for c in got][:5]
    assert any("full-text" in r.message for r in caplog.records)


# ---------- live (skipped when Ollama is unreachable) ----------

def _ollama_up() -> bool:
    from app.config import get_settings
    try:
        return httpx.get(f"{get_settings().ollama_url}/api/version", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.ollama
def test_live_embedding_dimension():
    if not _ollama_up():
        pytest.skip("Ollama unreachable")
    v = embed_texts(["broken headlamp"], kind="query")
    assert len(v[0]) == DIM
