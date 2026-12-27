"""Damage detection with Gemini vision (version "gemini-vision:<model>").

Gemini returns boxes as [ymin, xmin, ymax, xmax] on a 0-1000 grid; they are converted to the
relative BBox in contracts.py. Its confidence is self-reported, not calibrated: the pipeline still
sends anything below 0.5 to review. Errors raise VisionError so the job retries; a failed call never
turns into "no damage".
"""
from __future__ import annotations

import base64
import json

import httpx

from app.config import get_settings
from app.contracts import BBox, Detection

CLASSES = ["dent", "scratch", "crack", "glass_shatter", "lamp_broken", "tire_flat"]

PROMPT = """You inspect vehicle photos for an insurance adjuster.
List every visible area of damage on the vehicle. Use only these classes:
dent, scratch, crack (cracked body panel or bumper), glass_shatter (cracked or shattered window/windscreen),
lamp_broken (broken headlight/taillight/indicator), tire_flat (flat or burst tyre).
Severity: minor = cosmetic, small area; moderate = panel needs repair or a part needs replacing; severe = structural,
large area, or the vehicle is unsafe to drive.
confidence: how sure you are that this damage is real and correctly classed (0 to 1).
box_2d: [ymin, xmin, ymax, xmax] on a 0-1000 grid around the damaged area.
If the photo does not show a vehicle, set is_vehicle_photo false and return no detections.
If the vehicle shows no damage, return no detections. Do not guess damage you cannot see."""

SCHEMA = {
    "type": "object",
    "properties": {
        "is_vehicle_photo": {"type": "boolean"},
        "detections": {
            "type": "array",
            "maxItems": 10,
            "items": {
                "type": "object",
                "properties": {
                    "damage_class": {"type": "string", "enum": CLASSES},
                    "severity": {"type": "string", "enum": ["minor", "moderate", "severe"]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "box_2d": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000},
                               "minItems": 4, "maxItems": 4},
                },
                "required": ["damage_class", "severity", "confidence", "box_2d"],
            },
        },
    },
    "required": ["is_vehicle_photo", "detections"],
}


class VisionError(RuntimeError):
    pass


def to_bbox(box: list[int]) -> BBox | None:
    ymin, xmin, ymax, xmax = (min(max(v, 0), 1000) / 1000 for v in box)
    if ymax <= ymin or xmax <= xmin:
        return None
    return BBox(x=xmin, y=ymin, w=xmax - xmin, h=ymax - ymin)


def parse(text: str) -> list[Detection]:
    data = json.loads(text)
    out = []
    for d in data.get("detections") or []:
        if d.get("damage_class") not in CLASSES:
            continue
        bbox = to_bbox(d.get("box_2d") or [])
        if bbox is None:
            continue
        out.append(Detection(damage_class=d["damage_class"], severity=d["severity"],
                             score=min(max(float(d["confidence"]), 0.0), 1.0), bbox=bbox))
    return out


class GeminiVisionModel:
    def __init__(self, model: str | None = None):
        s = get_settings()
        self.model = model or s.vision_model or s.gemini_model
        self.version = f"gemini-vision:{self.model}"

    def detect(self, image_bytes: bytes) -> list[Detection]:
        s = get_settings()
        if not s.gemini_api_key:
            raise VisionError("gemini key not configured")
        payload = {
            "contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image_bytes).decode()}},
                {"text": PROMPT}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseJsonSchema": SCHEMA, "maxOutputTokens": 8192},
        }
        try:
            r = httpx.post(f"{s.gemini_url}/models/{self.model}:generateContent", json=payload,
                           timeout=s.llm_timeout_s, headers={"x-goog-api-key": s.gemini_api_key})
            r.raise_for_status()
            data = r.json()
        except httpx.HTTPStatusError as e:
            raise VisionError(f"gemini HTTP {e.response.status_code}: {e.response.text[:200]}") from e
        except (httpx.HTTPError, ValueError) as e:
            raise VisionError(f"gemini error: {type(e).__name__}") from e
        cands = data.get("candidates") or []
        if not cands or cands[0].get("finishReason") not in (None, "STOP"):
            raise VisionError(f"gemini gave no usable answer: {cands[0].get('finishReason') if cands else 'no candidates'}")
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        try:
            return parse(text)
        except (ValueError, KeyError, TypeError) as e:
            raise VisionError(f"gemini returned invalid JSON: {type(e).__name__}") from e
