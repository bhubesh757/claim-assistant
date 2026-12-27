# Data sources

| Data | Source | Licence | Use |
|---|---|---|---|
| Sample claim photos | [DrBimmer/car-parts-and-damage-dataset](https://huggingface.co/datasets/DrBimmer/car-parts-and-damage-dataset), folder "Car damages dataset" | MIT | Loaded as sample claims by `backend/scripts/load_samples.py`; images are not stored in this repo |
| Policy wording | Written for this project (`backend/policies/`) | Fictional | RAG corpus |

Damage detection on real photos uses Gemini vision (`VISION_PROVIDER=gemini`); photos are sent to Google's Gemini API.
Only use public or your own photos: face and number-plate blurring is not built yet.
CarDD is not used (its licence requires consent and forbids redistribution).
