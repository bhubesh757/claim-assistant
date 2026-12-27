"""Retrieval eval: hit@5 on eval/retrieval_questions.jsonl against the DB in DATABASE_URL.

    DATABASE_URL=... uv run python -m eval.eval_retrieval [--fts-only] [-v]

A question hits when any expected clause id is in the top 5. Finding specs go through
app.rag.retrieve (the worker's path, top 5 of its ranked output); free-text questions
through app.rag.search.search. Design target: hit@5 >= 0.90.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

from app.contracts import BBox, Finding
from app.db import connect
from app.rag import search as rag_search

QUESTIONS = Path(__file__).resolve().parent / "retrieval_questions.jsonl"
K = 5


def _finding(spec: dict) -> Finding:
    return Finding(id=uuid.uuid4(), photo_id=uuid.uuid4(), damage_class=spec["damage_class"], score=0.9,
                   severity=spec["severity"], bbox=BBox(x=0.1, y=0.1, w=0.2, h=0.2), model_version="eval")


def run(fts_only: bool = False, verbose: bool = False) -> dict:
    items = [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]
    if fts_only:
        rag_search.embed_queries = lambda texts: None
    hits, full, misses, t0 = 0, 0, [], time.monotonic()
    with connect() as conn:
        known = {r["id"] for r in conn.execute("SELECT id FROM policy_clauses").fetchall()}
        for it in items:
            unknown = set(it["expected_clause_ids"]) - known
            if unknown:
                raise SystemExit(f"expected ids not in DB (run ingest?): {sorted(unknown)}")
            if "finding" in it:
                got = rag_search.retrieve(conn, [_finding(it["finding"])], it["policy_version"], k=K)[:K]
                label = f"{it['finding']['damage_class']}/{it['finding']['severity']}"
            else:
                qv = rag_search.embed_queries([it["question"]])
                got = rag_search.search(conn, it["question"], it["policy_version"], n=K, qvec=qv[0] if qv else None)
                label = it["question"]
            ids = [c.id for c in got]
            exp = set(it["expected_clause_ids"])
            hit = bool(exp & set(ids))
            hits += hit
            full += exp <= set(ids)
            if not hit:
                misses.append({"q": label, "version": it["policy_version"], "expected": sorted(exp), "got": ids})
            if verbose:
                print(("HIT " if hit else "MISS"), it["policy_version"], label, ids)
    n = len(items)
    return {"n": n, "hit@5": round(hits / n, 3), "all_expected@5": round(full / n, 3),
            "mode": "fts-only" if fts_only else "hybrid", "seconds": round(time.monotonic() - t0, 1), "misses": misses}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fts-only", action="store_true", help="skip embeddings (tests the fallback path)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    res = run(a.fts_only, a.verbose)
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["hit@5"] >= 0.90 else 1)


if __name__ == "__main__":
    main()
