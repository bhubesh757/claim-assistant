"""FastAPI app. Run: uvicorn app.main:app --port 8700"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import db
from app.api import auth, claims, health, policies
from app.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if len(get_settings().jwt_secret) < 32:
        log.warning("JWT_SECRET is short or the dev default; set a random 32+ character secret in production")
    db.get_pool()
    yield
    db.close_pool()


app = FastAPI(title="Claim assistant", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
for r in (health.router, auth.router, policies.router, claims.router):
    app.include_router(r)
