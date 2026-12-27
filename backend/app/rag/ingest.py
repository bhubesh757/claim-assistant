"""Load policies/*.md into policy_clauses (idempotent).

    python -m app.rag.ingest            # uses DATABASE_URL
Re-embeds every clause, upserts by id, deletes clauses no longer in the files.
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Callable

import psycopg

from app.contracts import Clause
from app.rag.embed import embed_texts, to_pgvector
from app.rag.parse import POLICIES_DIR, parse_dir

log = logging.getLogger(__name__)
EmbedFn = Callable[[list[str]], list[list[float]]]


def clause_text(c: Clause) -> str:
    return f"{c.title}. {c.body}"


def ingest(conn: psycopg.Connection, policies_dir: Path = POLICIES_DIR,
           embed: EmbedFn = embed_texts) -> dict:
    clauses = parse_dir(policies_dir)
    if not clauses:
        raise ValueError(f"no clauses found in {policies_dir}")
    vectors = embed([clause_text(c) for c in clauses])
    ids = [c.id for c in clauses]
    with conn.transaction():
        for c, v in zip(clauses, vectors):
            conn.execute(
                "INSERT INTO policy_clauses (id, policy_version, section, title, body, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s::vector) "
                "ON CONFLICT (id) DO UPDATE SET policy_version = EXCLUDED.policy_version, "
                "section = EXCLUDED.section, title = EXCLUDED.title, body = EXCLUDED.body, "
                "embedding = EXCLUDED.embedding",
                (c.id, c.policy_version, c.section, c.title, c.body, to_pgvector(v)))
        deleted = conn.execute("DELETE FROM policy_clauses WHERE NOT (id = ANY(%s))", (ids,)).rowcount
    versions = sorted({c.policy_version for c in clauses})
    return {"upserted": len(clauses), "deleted": deleted, "versions": versions}


def main() -> None:
    from app.db import connect, migrate

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    t0 = time.monotonic()
    with connect() as conn:
        migrate(conn)
        stats = ingest(conn)
    print(f"ingest: {stats} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    sys.exit(main())
