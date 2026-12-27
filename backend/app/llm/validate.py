"""Checks a draft before anyone sees it: shape, clause ids, one item per finding, no approval language."""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from app.contracts import Clause, DraftBody, Finding

# The draft must never decide the claim; that is the adjuster's job (design anti-goal).
_DECISION = re.compile(r"\b(claim (is|has been|will be) (approved|accepted|paid|settled)|"
                       r"(we|i) (approve|will pay|have paid)|approve[ds]? (this|the) claim|"
                       r"pay(ing)? (out )?(this|the) claim|payment (is|has been) (authori[sz]ed|made))\b", re.I)


class DraftInvalid(ValueError):
    pass


def validate_draft(raw: str | dict, findings: list[Finding], clauses: list[Clause]) -> DraftBody:
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        body = DraftBody.model_validate(data)
    except json.JSONDecodeError as e:
        raise DraftInvalid(f"not valid JSON ({e.msg} at char {e.pos})") from e
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(p) for p in first["loc"])
        raise DraftInvalid(f"schema error at {loc}: {first['msg']}") from e

    known = {c.id for c in clauses}
    by_id = {f.id: f for f in findings}
    seen: set = set()
    for i, it in enumerate(body.items):
        f = by_id.get(it.finding_id)
        if f is None:
            raise DraftInvalid(f"items[{i}] has unknown finding_id {it.finding_id}")
        if it.finding_id in seen:
            raise DraftInvalid(f"finding {it.finding_id} has more than one item")
        seen.add(it.finding_id)
        if (it.damage_class, it.severity) != (f.damage_class, f.severity):
            raise DraftInvalid(f"items[{i}] says {it.damage_class}/{it.severity} but finding is "
                               f"{f.damage_class}/{f.severity}")
        if not it.clause_ids:
            raise DraftInvalid(f"items[{i}] cites no clause")
        bad = [c for c in it.clause_ids if c not in known]
        if bad:
            raise DraftInvalid(f"items[{i}] cites clause ids not in the retrieved set: {bad}")
    missing = [str(f.id) for f in findings if f.id not in seen]
    if missing:
        raise DraftInvalid(f"no item for finding(s) {missing}")
    texts = [body.summary, body.recommendation, *body.caveats, *(it.assessment for it in body.items)]
    for t in texts:
        if _DECISION.search(t):
            raise DraftInvalid("draft states a claim decision (approve/pay); only the adjuster decides")
    return body
