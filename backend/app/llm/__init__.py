"""Claim-note drafting: draft_note(findings, clauses, claim_description) -> DraftResult."""
from app.llm.draft import draft_note
from app.llm.prompt import PROMPT_VERSION

__all__ = ["draft_note", "PROMPT_VERSION"]
