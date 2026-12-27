"""Submit public, MIT-licensed car-damage photos as sample claims.

Source: Hugging Face dataset DrBimmer/car-parts-and-damage-dataset (MIT licence), folder "Car damages dataset".
Photos are downloaded to a temp dir, uploaded through the public API like an adjuster would, and not kept.

  API_URL=https://... DEMO_EMAIL=adjuster@demo.local DEMO_PASSWORD=... uv run python scripts/load_samples.py --n 12
"""
from __future__ import annotations

import argparse
import os
import random
import time
import urllib.parse

import httpx

REPO = "DrBimmer/car-parts-and-damage-dataset"
FOLDER = "Car damages dataset/File1/img/"
POLICIES = ["POL-1001", "POL-1002", "POL-2001", "POL-2002"]
DESCRIPTIONS = [
    "Sample claim from a public dataset photo. Damage found in a car park; no third party.",
    "Sample claim from a public dataset photo. Low-speed collision while reversing.",
    "Sample claim from a public dataset photo. Damage noticed after the vehicle was parked on the street.",
    "Sample claim from a public dataset photo. Minor collision at a junction.",
]


def list_images() -> list[str]:
    r = httpx.get(f"https://huggingface.co/api/datasets/{REPO}", timeout=30)
    r.raise_for_status()
    return sorted(s["rfilename"] for s in r.json()["siblings"]
                  if s["rfilename"].startswith(FOLDER) and s["rfilename"].lower().endswith((".jpg", ".jpeg", ".png")))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--seed", type=int, default=2027)
    ap.add_argument("--wait", action="store_true", help="wait for each claim to finish processing")
    a = ap.parse_args()
    api = os.environ["API_URL"].rstrip("/")
    c = httpx.Client(base_url=api, timeout=120)
    tok = c.post("/auth/login", json={"email": os.environ.get("DEMO_EMAIL", "adjuster@demo.local"),
                                      "password": os.environ["DEMO_PASSWORD"]})
    tok.raise_for_status()
    h = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    rng = random.Random(a.seed)
    files = rng.sample(list_images(), a.n)
    hf = httpx.Client(timeout=60, follow_redirects=True)
    ids = []
    for i, f in enumerate(files):
        img = hf.get(f"https://huggingface.co/datasets/{REPO}/resolve/main/{urllib.parse.quote(f)}")
        img.raise_for_status()
        ext = f.rsplit(".", 1)[-1].lower()
        mime = "image/png" if ext == "png" else "image/jpeg"
        r = c.post("/claims", headers=h, data={"policy_no": POLICIES[i % 4], "description": DESCRIPTIONS[i % 4] +
                   f" Source: {REPO} ({f.rsplit('/', 1)[-1]}), MIT licence."},
                   files={"photos": (f.rsplit("/", 1)[-1], img.content, mime)})
        r.raise_for_status()
        ids.append(r.json()["id"])
        print(f"submitted {r.json()['id']}  {f.rsplit('/', 1)[-1]}")
    if not a.wait:
        return
    for cid in ids:
        while True:
            d = c.get(f"/claims/{cid}", headers=h).json()
            if d["status"] not in ("RECEIVED", "PROCESSING"):
                break
            time.sleep(4)
        gen = d["draft"]["generated_by"] if d["draft"] else "-"
        print(f"{cid}  {d['status']:<13} findings={len(d['findings'])}  draft={gen}  {d['status_reason'] or ''}")


if __name__ == "__main__":
    main()
