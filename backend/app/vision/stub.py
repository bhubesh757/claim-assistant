"""STUB vision model (not a trained model). Deterministic fake detections so the pipeline can run end to end.

Same image bytes -> same detections (seeded from sha256). A nearly uniform image (grayscale stddev < 4)
returns no detections, so NEEDS_PHOTO can be demoed. Replaced by a trained model in phase 3.
"""
from __future__ import annotations

import hashlib
import io
import random

from PIL import Image, ImageStat

from app.contracts import BBox, Detection

CLASSES = ["dent", "scratch", "crack", "glass_shatter", "lamp_broken", "tire_flat"]
SEVERITIES = ["minor", "moderate", "severe"]
BLANK_STDDEV = 4.0


class StubVisionModel:
    version = "stub-0.1"

    def detect(self, image_bytes: bytes) -> list[Detection]:
        img = Image.open(io.BytesIO(image_bytes)).convert("L")
        if ImageStat.Stat(img).stddev[0] < BLANK_STDDEV:
            return []
        rng = random.Random(hashlib.sha256(image_bytes).digest())
        out = []
        for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
            x, y = rng.uniform(0.0, 0.7), rng.uniform(0.0, 0.7)
            w, h = rng.uniform(0.1, min(0.35, 1 - x)), rng.uniform(0.1, min(0.35, 1 - y))
            out.append(Detection(
                damage_class=rng.choice(CLASSES),
                score=round(rng.uniform(0.35, 0.98), 3),
                severity=rng.choice(SEVERITIES),
                bbox=BBox(x=round(x, 4), y=round(y, 4), w=round(w, 4), h=round(h, 4)),
            ))
        return out
