"""Hybrid clause search: pgvector cosine + Postgres full-text, fused with reciprocal rank fusion.

retrieve(conn, findings, policy_version, k) is the entry point the worker calls. If the embedding
call fails it falls back to full-text only (logged) and never raises for that.
"""
from __future__ import annotations

import logging
import re

import psycopg
from psycopg.rows import dict_row

from app.contracts import Clause, Finding
from app.rag.embed import EmbedError, embed_texts, to_pgvector

log = logging.getLogger(__name__)

RRF_K = 60            # standard RRF constant
CANDIDATES = 20       # per ranker, before fusion
MAX_TOTAL = 12        # cap on clauses returned by retrieve()
GENERAL_SECTIONS = ("4.1", "6.3")   # compulsory excess, assessment by an adjuster

CLASS_TERMS = {
    "dent": "dent dents dented body panel",
    "scratch": "scratch scratches scuff paintwork paint",
    "crack": "crack cracked split bumper panel trim",
    "glass_shatter": "glass windscreen window shattered broken glass",
    "lamp_broken": "lamp headlamp tail lamp light unit broken lens",
    "tire_flat": "tyre flat tyre puncture wheel",
}
SEVERITY_TERMS = {
    "minor": "minor small light cosmetic damage threshold",
    "moderate": "moderate damage repair",
    "severe": "severe structural damage inspection total loss",
}
# US -> policy (UK) spelling, used for the full-text side only.
SYNONYMS = {"tire": "tyre", "tires": "tyres", "windshield": "windscreen", "headlight": "headlamp",
            "headlights": "headlamps", "taillight": "tail lamp", "fender": "wing", "hood": "bonnet",
            "trunk": "boot", "deductible": "excess"}


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: score(id) = sum over rankings of 1 / (k + rank), rank from 1."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def fts_query(text: str) -> str:
    """Turn free text into an OR query for websearch_to_tsquery (an AND of many words matches nothing)."""
    words = []
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) < 3 or w == "or":
            continue
        words.extend(SYNONYMS.get(w, w).split())
    return " or ".join(dict.fromkeys(words))


def finding_query(damage_class: str, severity: str) -> str:
    return f"{severity} {damage_class.replace('_', ' ')}: {CLASS_TERMS[damage_class]} {SEVERITY_TERMS[severity]}"


def _rows(conn: psycopg.Connection, sql: str, params: tuple) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def search(conn: psycopg.Connection, text: str, policy_version: str, n: int = 5,
           qvec: list[float] | None = None) -> list[Clause]:
    """Hybrid search for one query. qvec None means full-text only."""
    cols = "id, policy_version, section, title, body"
    rankings: list[list[str]] = []
    by_id: dict[str, dict] = {}
    if qvec is not None:
        rows = _rows(conn, f"SELECT {cols} FROM policy_clauses WHERE policy_version = %s "
                           "AND embedding IS NOT NULL ORDER BY embedding <=> %s::vector LIMIT %s",
                     (policy_version, to_pgvector(qvec), CANDIDATES))
        rankings.append([r["id"] for r in rows])
        by_id.update({r["id"]: r for r in rows})
    q = fts_query(text)
    if q:
        rows = _rows(conn, f"SELECT {cols} FROM policy_clauses, websearch_to_tsquery('english', %s) q "
                           "WHERE policy_version = %s AND tsv @@ q "
                           "ORDER BY ts_rank(tsv, q) DESC, id LIMIT %s",
                     (q, policy_version, CANDIDATES))
        rankings.append([r["id"] for r in rows])
        by_id.update({r["id"]: r for r in rows})
    return [Clause(**by_id[cid], score=score) for cid, score in rrf(rankings)[:n]]


def embed_queries(texts: list[str]) -> list[list[float]] | None:
    """Query embeddings, or None (logged) when Ollama is unavailable."""
    try:
        return embed_texts(texts, kind="query", timeout=20.0)
    except EmbedError as e:
        log.warning("query embedding failed, using full-text search only: %s", e)
        return None


def retrieve(conn: psycopg.Connection, findings: list[Finding], policy_version: str,
             k: int = 5) -> list[Clause]:
    """Clauses for a claim: top k per distinct damage class, plus general clauses, at most MAX_TOTAL."""
    pairs = list(dict.fromkeys((f.damage_class, f.severity) for f in findings))
    if not pairs:
        return []
    queries = [finding_query(c, s) for c, s in pairs]
    vecs = embed_queries(queries)

    per_class: dict[str, dict[str, Clause]] = {}
    for i, ((cls, _sev), q) in enumerate(zip(pairs, queries)):
        bucket = per_class.setdefault(cls, {})
        for c in search(conn, q, policy_version, n=k, qvec=vecs[i] if vecs else None):
            if c.id not in bucket or c.score > bucket[c.id].score:
                bucket[c.id] = c
    ranked = [sorted(b.values(), key=lambda c: -c.score)[:k] for b in per_class.values()]

    # Round-robin across classes so every class keeps its best clauses when the cap bites.
    limit = min(k * len(ranked), MAX_TOTAL - len(GENERAL_SECTIONS))
    out: dict[str, Clause] = {}
    for rank in range(k):
        for lst in ranked:
            if rank < len(lst) and len(out) < limit:
                out.setdefault(lst[rank].id, lst[rank])

    general_ids = [f"{policy_version}-{s}" for s in GENERAL_SECTIONS]
    missing = [g for g in general_ids if g not in out]
    if missing:
        for r in _rows(conn, "SELECT id, policy_version, section, title, body FROM policy_clauses "
                             "WHERE id = ANY(%s) ORDER BY id", (missing,)):
            if len(out) < MAX_TOTAL:
                out[r["id"]] = Clause(**r, score=0.0)
    if not out:
        log.warning("no clauses found for policy_version=%s", policy_version)
    return list(out.values())
