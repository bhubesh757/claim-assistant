from __future__ import annotations

from functools import lru_cache

from app.contracts import VisionModel
from app.vision.stub import StubVisionModel


@lru_cache
def get_vision_model() -> VisionModel:
    return StubVisionModel()
