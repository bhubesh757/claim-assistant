# Build plan v0.1: rollout steps 1 to 3 (pipeline, stub vision, RAG + draft note)

Scope of this build: the design in `claim-assistant-design.md`, rollout steps 1-3, sized for **nova** (3.7 GB RAM, no GPU).
Deviations from the design, on purpose: Postgres job table instead of RabbitMQ, pgvector + tsvector instead of Qdrant,
local disk instead of S3, a **stub vision model** (clearly labelled) instead of a trained Mask R-CNN (training is phase 3).

## Runtime

| Piece | Where | Notes |
|---|---|---|
| Postgres 16 + pgvector | nova, container `claimassist-db-1`, `127.0.0.1:5434` | already running |
| API (FastAPI, uvicorn) | nova, container, host network, port **8700** | |
| Worker (`python -m app.worker`) | nova, container, host network | polls `jobs` |
| Ollama | nova host, `127.0.0.1:11434` | `nomic-embed-text` (768-d), LLM `qwen3.5:2b` |
| Web (static) | GitHub Pages, repo `bhubesh757/claim-assistant` | API base from build var `VITE_API_URL` |
| Public API URL | Cloudflare quick tunnel on nova -> 8700 | |

Local dev: `ssh -fN -L 15434:127.0.0.1:5434 -L 21434:127.0.0.1:11434 bhubesh@nova.local`; `backend/.env` (gitignored) holds
`DATABASE_URL`, `TEST_DATABASE_URL_BACKEND`, `TEST_DATABASE_URL_RAG`, `OLLAMA_URL`. In `backend/`: `uv sync`, `uv run pytest`.

## Shared, owned by the lead (do not change shape without saying so in your report)

- `backend/app/contracts.py`: pydantic types and the RAG/LLM entry points.
- `backend/migrations/001_init.sql`: schema. A new table/column needs `002_*.sql`; say so in the report.
- `backend/app/config.py`: settings. Agents may **add** fields; never rename.
- `backend/app/db.py`: `connection()`, `connect()`, `migrate()`, `seed()`, `reset_for_tests()`.
- `backend/pyproject.toml`: agents may add dependencies with `uv add`.

## File ownership

| Agent | Owns |
|---|---|
| backend-engineer | `backend/app/main.py`, `backend/app/api/`, `backend/app/auth.py`, `backend/app/storage.py`, `backend/app/images.py`, `backend/app/vision/`, `backend/app/worker/`, `backend/tests/test_api*.py`, `backend/tests/test_worker*.py`, `backend/tests/conftest.py`, `backend/Dockerfile` |
| ai-engineer | `backend/app/rag/`, `backend/app/llm/`, `backend/policies/`, `backend/eval/`, `backend/tests/test_rag*.py`, `backend/tests/test_llm*.py` |
| frontend-engineer | `web/` |
| lead | everything else: deploy, CI, docs, root files |

Tests: backend tests use `TEST_DATABASE_URL_BACKEND`, RAG tests use `TEST_DATABASE_URL_RAG` (each may truncate its own DB).
Tests must not need a network LLM: fake the Ollama HTTP calls (embedding tests may be marked `@pytest.mark.ollama` and skipped when `OLLAMA_URL` is unreachable).

## Pipeline (worker, one job per claim)

1. Claim `RECEIVED` -> worker locks job (`SELECT ... FOR UPDATE SKIP LOCKED`), claim -> `PROCESSING`, event `processing`.
2. Vision: for each photo, `VisionModel.detect(bytes)` -> insert `findings` (event `vision`, duration).
   No findings on any photo -> `NEEDS_PHOTO` with reason, done. Any finding with score < 0.5 -> remember "low confidence".
3. `app.rag.retrieve(conn, findings, policy_version)` -> clauses (event `retrieval`, ids).
4. `app.llm.draft_note(findings, clauses, description)` -> `DraftResult` (event `draft`, latency, generated_by, valid).
5. Insert `drafts` (`ON CONFLICT (claim_id, model_version, prompt_version) DO NOTHING`).
   `valid and not low confidence` -> `DRAFT`; else `NEEDS_REVIEW` with reason.
6. Unexpected exception -> job `attempts+1`, `run_after = now() + 30s * attempts`; at `job_max_attempts` job `dead`, claim `FAILED`.
   Stale `running` jobs older than `job_lock_timeout_s` are re-queued.

Stub vision (`app/vision/stub.py`, version `stub-0.1`): deterministic from the image's sha256 (same photo, same findings),
0-3 detections, classes from `DamageClass`, plausible bboxes; an image that is almost uniform (stddev of grayscale < 4)
yields no findings (so `NEEDS_PHOTO` can be demoed). The UI and draft must show the model version so nobody mistakes it for a real model.

## HTTP API (JSON; all `/claims*` and `/policies` need `Authorization: Bearer <jwt>`)

```
POST /auth/login            {email, password} -> {access_token, token_type:"bearer", user:{id,email,role}}   401 on bad creds
GET  /me                    -> {id,email,role}
GET  /policies              -> [{policy_no, policy_version, holder_name, vehicle}]
POST /claims                multipart: policy_no (str), description (str, optional), photos (1..max_photos files, jpeg/png/webp by content)
                            -> 202 {id, status:"RECEIVED"}      400 bad image / too many; 404 unknown policy; 413 too large
GET  /claims?status=&limit=50 -> [{id, policy_no, status, status_reason, created_at, updated_at, photo_count, finding_count}]
GET  /claims/{id}           -> {id, policy_no, policy_version, status, status_reason, description, created_at, updated_at, processed_at,
                                photos:[{id, url, width, height}],
                                findings:[{id, photo_id, damage_class, score, severity, bbox:{x,y,w,h}, model_version}],
                                draft: null | {id, body:DraftBody, clause_ids, retrieved_ids, generated_by, model_version, prompt_version, llm_model, latency_ms, created_at},
                                clauses:[{id, section, title, body}]   (every clause in draft.retrieved_ids),
                                decision: null | {action, edits, note, user_email, at},
                                events:[{stage, detail, duration_ms, at}]}
GET  /claims/{id}/photos/{photo_id}  -> image bytes (auth required; the web app fetches with the token and uses a blob URL)
POST /claims/{id}/decision  {action:"approve"|"edit"|"reject", edits?: DraftBody (required for edit), note?: str}
                            -> 200 claim detail;  409 if already decided or status not in (DRAFT, NEEDS_REVIEW)
                            approve/edit -> APPROVED, reject -> REJECTED
POST /claims/{id}/retry     -> 202; only from FAILED or NEEDS_REVIEW (re-queues the job)
GET  /healthz               -> {status:"ok"}
GET  /readyz                -> {status:"ok", db:true}   503 when the DB is down
GET  /metrics/summary       -> {claims_by_status:{...}, queue_depth, oldest_queued_s, dead_jobs, avg_processing_ms} (auth)
```

Uploads: check type by content (Pillow), re-encode to JPEG (drops EXIF), max side 1600 px, store under `storage_dir/claims/<claim_id>/<photo_id>.jpg`.
Errors: `{"detail": "..."}`. CORS from `cors_origins`.

## Definition of done (each agent)

Own tests pass with `uv run pytest <your tests>`; nothing outside your files changed (except `uv add`); a short report:
what you built, how to run it, anything the lead must do (new settings, migrations, env vars).
