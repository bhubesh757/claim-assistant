"""Shared contracts between the API/worker (backend) and the RAG/LLM layer (ai).

Owned by the lead. Agents import from here; do not change shapes without telling the lead.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

DamageClass = Literal["dent", "scratch", "crack", "glass_shatter", "lamp_broken", "tire_flat"]
Severity = Literal["minor", "moderate", "severe"]
Coverage = Literal["covered", "excluded", "unclear"]


class ClaimStatus(str, Enum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    DRAFT = "DRAFT"
    NEEDS_PHOTO = "NEEDS_PHOTO"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FAILED = "FAILED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class BBox(BaseModel):
    """Relative to the image, all in 0..1."""
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(ge=0, le=1)
    h: float = Field(ge=0, le=1)


class Detection(BaseModel):
    """Output of a vision model for one photo (before it is stored)."""
    damage_class: DamageClass
    score: float = Field(ge=0, le=1)
    severity: Severity
    bbox: BBox


class Finding(BaseModel):
    """A stored detection, as passed to the RAG/LLM layer."""
    id: UUID
    photo_id: UUID
    damage_class: DamageClass
    score: float
    severity: Severity
    bbox: BBox
    model_version: str


class Clause(BaseModel):
    id: str                 # e.g. 'STD-2025-4.2'
    policy_version: str
    section: str
    title: str
    body: str
    score: float = 0.0      # fused retrieval score (higher is better)


class DraftItem(BaseModel):
    finding_id: UUID
    damage_class: DamageClass
    severity: Severity
    assessment: str
    clause_ids: list[str]
    coverage: Coverage


class DraftBody(BaseModel):
    summary: str
    items: list[DraftItem]
    recommendation: str
    caveats: list[str] = []


class DraftResult(BaseModel):
    body: DraftBody
    clause_ids: list[str]           # union of all items' clause_ids
    retrieved_ids: list[str]        # every clause shown to the LLM
    generated_by: Literal["llm", "template"]
    prompt_version: str
    llm_model: str | None
    latency_ms: int
    valid: bool                     # passed schema + clause-id + finding-coverage checks
    invalid_reason: str | None = None


class VisionModel(Protocol):
    version: str

    def detect(self, image_bytes: bytes) -> list[Detection]: ...


# RAG/LLM entry points the worker calls (implemented in app.rag / app.llm):
#   app.rag.retrieve(conn, findings: list[Finding], policy_version: str, k: int = 5) -> list[Clause]
#   app.llm.draft_note(findings: list[Finding], clauses: list[Clause], claim_description: str | None) -> DraftResult
#       draft_note never raises for LLM problems: it retries once, then returns a template draft with valid=False.
#   app.rag.ingest.main()  -> CLI: python -m app.rag.ingest  (idempotent, re-embeds all clauses)
