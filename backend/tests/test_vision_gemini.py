import json

import httpx
import pytest

from app.config import get_settings
from app.vision import gemini


def _resp(body, finish="STOP"):
    return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": json.dumps(body)}]}}]}


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")


def test_box_conversion():
    b = gemini.to_bbox([100, 200, 500, 600])
    assert (b.x, b.y, b.w, b.h) == pytest.approx((0.2, 0.1, 0.4, 0.4))
    assert gemini.to_bbox([500, 500, 400, 600]) is None


def test_parse_drops_unknown_class_and_bad_box():
    text = json.dumps({"is_vehicle_photo": True, "detections": [
        {"damage_class": "dent", "severity": "moderate", "confidence": 0.9, "box_2d": [10, 10, 200, 300]},
        {"damage_class": "rust", "severity": "minor", "confidence": 0.9, "box_2d": [10, 10, 200, 300]},
        {"damage_class": "scratch", "severity": "minor", "confidence": 1.4, "box_2d": [300, 10, 200, 300]}]})
    out = gemini.parse(text)
    assert [d.damage_class for d in out] == ["dent"]


def test_detect_sends_key_in_header_only(monkeypatch, key):
    seen = {}

    def fake_post(url, json=None, timeout=None, headers=None):
        seen["url"], seen["headers"] = url, headers
        return httpx.Response(200, json=_resp({"is_vehicle_photo": True, "detections": [
            {"damage_class": "lamp_broken", "severity": "severe", "confidence": 0.8, "box_2d": [0, 0, 500, 500]}]}),
            request=httpx.Request("POST", url))

    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    out = gemini.GeminiVisionModel("m").detect(b"jpeg")
    assert out[0].damage_class == "lamp_broken" and out[0].score == 0.8
    assert "test-key" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "test-key"


def test_detect_errors_raise_not_empty(monkeypatch, key):
    monkeypatch.setattr(gemini.httpx, "post", lambda url, **k: httpx.Response(
        500, text="boom", request=httpx.Request("POST", url)))
    with pytest.raises(gemini.VisionError):
        gemini.GeminiVisionModel("m").detect(b"jpeg")
    monkeypatch.setattr(gemini.httpx, "post", lambda url, **k: httpx.Response(
        200, json=_resp({}, finish="SAFETY"), request=httpx.Request("POST", url)))
    with pytest.raises(gemini.VisionError):
        gemini.GeminiVisionModel("m").detect(b"jpeg")


def test_no_key_raises(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    with pytest.raises(gemini.VisionError):
        gemini.GeminiVisionModel("m").detect(b"jpeg")
