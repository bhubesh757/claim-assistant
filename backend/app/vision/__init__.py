from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.contracts import VisionModel
from app.vision.stub import StubVisionModel


@lru_cache
def get_vision_model() -> VisionModel:
    if get_settings().vision_provider == "gemini":
        from app.vision.gemini import GeminiVisionModel
        return GeminiVisionModel()
    return StubVisionModel()
