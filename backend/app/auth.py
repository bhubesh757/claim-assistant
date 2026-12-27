"""Password check (bcrypt) and JWT bearer tokens (HS256)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.db import connection

_bearer = HTTPBearer(auto_error=False)
# Compared against when the email is unknown, so both paths cost one bcrypt check.
_DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=12))


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def authenticate(email: str, password: str) -> dict | None:
    with connection() as conn:
        user = conn.execute("SELECT id, email, role, password_hash FROM users WHERE lower(email) = lower(%s)",
                            (email.strip(),)).fetchone()
    hashed = user["password_hash"].encode() if user else _DUMMY_HASH
    try:
        ok = bcrypt.checkpw(password.encode(), hashed)
    except ValueError:
        ok = False
    if not (user and ok):
        return None
    return {"id": user["id"], "email": user["email"], "role": user["role"]}


def create_token(user: dict) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user["id"]), "email": user["email"], "role": user["role"],
               "iat": now, "exp": now + timedelta(minutes=s.jwt_ttl_minutes)}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized("not authenticated")
    try:
        payload = jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"],
                             options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        raise _unauthorized("invalid or expired token")
    with connection() as conn:
        user = conn.execute("SELECT id, email, role FROM users WHERE id::text = %s", (payload["sub"],)).fetchone()
    if user is None:
        raise _unauthorized("user no longer exists")
    return user
