"""Draft eval: run draft_note on eval/draft_cases.json, report validity rate and latency.

    DATABASE_URL=... uv run python -m eval.eval_draft [--provider gemini|ollama|template] [--model ID] [--out results.json]

Uses the real retrieval (DB in DATABASE_URL) and the configured LLM. Calls run one at a time.
"""
from __future__ import annotations

import argparse
import json
import os
import uuid
from pathlib import Path

CASES = Path(__file__).resolve().parent / "draft_cases.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--provider")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.provider:
        os.environ["LLM_PROVIDER"] = a.provider
    if a.model:   # applies to the chosen provider
        key = "GEMINI_MODEL" if (a.provider or os.environ.get("LLM_PROVIDER", "gemini")) == "gemini" else "LLM_MODEL"
        os.environ[key] = a.model

    from app.config import get_settings
    from app.contracts import BBox, Finding
    from app.db import connect
    from app.llm import draft_note
    from app.rag import retrieve

    get_settings.cache_clear()
    s = get_settings()
    cases = json.loads(CASES.read_text())
    rows = []
    with connect() as conn:
        for case in cases:
            findings = [Finding(id=uuid.uuid4(), photo_id=uuid.uuid4(), damage_class=c, severity=sev, score=sc,
                                bbox=BBox(x=0.2, y=0.2, w=0.3, h=0.3), model_version="eval")
                        for c, sev, sc in case["findings"]]
            clauses = retrieve(conn, findings, case["policy_version"])
            r = draft_note(findings, clauses, case["description"])
            row = {"case": case["name"], "valid": r.valid, "generated_by": r.generated_by,
                   "latency_s": round(r.latency_ms / 1000, 1), "invalid_reason": r.invalid_reason,
                   "items": [{"class": it.damage_class, "coverage": it.coverage, "clauses": it.clause_ids,
                              "assessment": it.assessment} for it in r.body.items],
                   "summary": r.body.summary, "recommendation": r.body.recommendation}
            rows.append(row)
            print(json.dumps(row, indent=1), flush=True)
    llm_valid = sum(1 for x in rows if x["valid"] and x["generated_by"] == "llm")
    lat = sorted(x["latency_s"] for x in rows)
    model = {"gemini": s.gemini_model, "ollama": s.llm_model, "anthropic": s.anthropic_model}.get(s.llm_provider)
    summary = {"provider": s.llm_provider, "model": model, "cases": len(rows),
               "llm_valid_rate": round(llm_valid / len(rows), 2),
               "latency_s_median": lat[len(lat) // 2], "latency_s_max": lat[-1]}
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
