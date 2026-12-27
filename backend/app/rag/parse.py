"""Parse policy markdown into clauses.

A clause is a `### <section> <title>` heading and the text up to the next heading.
The policy version is the file name stem (policies/STD-2025.md -> STD-2025).
"""
from __future__ import annotations

import re
from pathlib import Path

from app.contracts import Clause

POLICIES_DIR = Path(__file__).resolve().parents[2] / "policies"
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_CLAUSE = re.compile(r"^(\d+(?:\.\d+)+)\s+(.+)$")


def parse_markdown(text: str, policy_version: str) -> list[Clause]:
    clauses: list[Clause] = []
    current: dict | None = None
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            if current:
                clauses.append(_finish(current, policy_version))
                current = None
            cm = _CLAUSE.match(m.group(2).strip()) if m.group(1) == "###" else None
            if cm:
                current = {"section": cm.group(1), "title": cm.group(2).strip(), "lines": []}
            continue
        if current is not None:
            current["lines"].append(line)
    if current:
        clauses.append(_finish(current, policy_version))
    ids = [c.id for c in clauses]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate clause ids in {policy_version}: {sorted(dupes)}")
    return clauses


def _finish(cur: dict, version: str) -> Clause:
    body = " ".join(" ".join(cur["lines"]).split())
    if not body:
        raise ValueError(f"clause {version}-{cur['section']} has no body")
    return Clause(id=f"{version}-{cur['section']}", policy_version=version,
                  section=cur["section"], title=cur["title"], body=body)


def parse_dir(path: Path = POLICIES_DIR) -> list[Clause]:
    out: list[Clause] = []
    for f in sorted(path.glob("*.md")):
        out.extend(parse_markdown(f.read_text(encoding="utf-8"), f.stem))
    return out
