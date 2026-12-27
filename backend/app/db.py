"""Database helpers and the migration runner. Owned by the lead.

Usage: `python -m app.db migrate` applies backend/migrations/*.sql in order (idempotent),
`python -m app.db seed` adds fictional policies and the demo user.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
_pool: ConnectionPool | None = None


def get_pool(url: str | None = None) -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(url or get_settings().database_url, min_size=1, max_size=5,
                               kwargs={"row_factory": dict_row}, open=True)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    """A pooled connection; commits on success, rolls back on error."""
    with get_pool().connection() as conn:
        yield conn


def connect(url: str | None = None) -> psycopg.Connection:
    """A standalone connection (scripts, tests)."""
    return psycopg.connect(url or get_settings().database_url, row_factory=dict_row)


def migrate(conn: psycopg.Connection) -> list[str]:
    applied = []
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.stem in done:
            continue
        conn.execute(f.read_text())
        conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (f.stem,))
        applied.append(f.stem)
    conn.commit()
    return applied


POLICIES = [
    # Fictional policies. STD-2025 is the standard wording, PLUS-2025 adds glass and tyre cover.
    ("POL-1001", "STD-2025", "A. Rivera (fictional)", "2019 Hatchback"),
    ("POL-1002", "STD-2025", "K. Osei (fictional)", "2021 Saloon"),
    ("POL-2001", "PLUS-2025", "M. Tanaka (fictional)", "2022 SUV"),
    ("POL-2002", "PLUS-2025", "S. Iyer (fictional)", "2018 Estate"),
]


def seed(conn: psycopg.Connection) -> None:
    import bcrypt

    s = get_settings()
    for p in POLICIES:
        conn.execute("INSERT INTO policies(policy_no, policy_version, holder_name, vehicle) VALUES (%s,%s,%s,%s) "
                     "ON CONFLICT (policy_no) DO NOTHING", p)
    if s.demo_password:
        h = bcrypt.hashpw(s.demo_password.encode(), bcrypt.gensalt()).decode()
        conn.execute("INSERT INTO users(email, password_hash, role) VALUES (%s,%s,'adjuster') "
                     "ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash", (s.demo_email, h))
    conn.commit()


def reset_for_tests(conn: psycopg.Connection) -> None:
    """Truncate every app table (tests only)."""
    conn.execute("TRUNCATE claim_events, jobs, decisions, drafts, findings, photos, claims, policies, users, policy_clauses CASCADE")
    conn.commit()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "migrate"
    with connect() as c:
        if cmd == "migrate":
            print("applied:", migrate(c) or "nothing new")
        elif cmd == "seed":
            seed(c)
            print("seeded")
        else:
            sys.exit(f"unknown command {cmd}")
