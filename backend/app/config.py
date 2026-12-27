"""Settings, read from the environment (and backend/.env when present). Owned by the lead."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(Path(__file__).resolve().parent.parent / ".env"), extra="ignore")

    database_url: str = "postgresql://claim:claim@127.0.0.1:5434/claimassist"
    storage_dir: str = "./storage"            # photos and masks (local disk; S3 later)
    jwt_secret: str = "dev-only-change-me"
    jwt_ttl_minutes: int = 720
    cors_origins: str = "http://localhost:5173,https://bhubesh757.github.io"   # comma separated
    max_upload_mb: int = 8
    max_photos: int = 8

    # Worker / queue
    job_max_attempts: int = 3
    job_poll_seconds: float = 2.0
    job_lock_timeout_s: int = 600

    # Vision
    vision_provider: str = "stub"             # stub | gemini
    vision_model: str | None = None           # defaults to gemini_model

    # RAG / LLM
    ollama_url: str = "http://127.0.0.1:11434"
    embed_model: str = "nomic-embed-text"
    llm_provider: str = "gemini"              # gemini | ollama | anthropic | template
    llm_model: str = "qwen3.5:2b"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-haiku-5-5"
    llm_timeout_s: float = 120.0
    gemini_api_key: str | None = None         # sent only in the x-goog-api-key header
    gemini_model: str = "gemini-3.5-flash-lite"  # stable Flash-Lite (aistudio.google.com/docs/models, Dec 2026); used for drafts and vision
    gemini_url: str = "https://generativelanguage.googleapis.com/v1beta"

    # Seeded demo user (created by app.db.seed if missing)
    demo_email: str = "adjuster@demo.local"
    demo_password: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
