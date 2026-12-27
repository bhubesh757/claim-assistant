-- Claim assistant schema v1. Owned by the lead; change only through a new numbered file.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email         text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    role          text NOT NULL DEFAULT 'adjuster' CHECK (role IN ('adjuster', 'admin')),
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Fictional policies. policy_version selects which wording (clause set) applies.
CREATE TABLE IF NOT EXISTS policies (
    policy_no      text PRIMARY KEY,
    policy_version text NOT NULL,
    holder_name    text NOT NULL,
    vehicle        text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS claims (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    policy_no      text NOT NULL REFERENCES policies(policy_no),
    policy_version text NOT NULL,
    status         text NOT NULL DEFAULT 'RECEIVED' CHECK (status IN
                   ('RECEIVED','PROCESSING','DRAFT','NEEDS_PHOTO','NEEDS_REVIEW','FAILED','APPROVED','REJECTED')),
    status_reason  text,
    description    text,
    created_by     uuid REFERENCES users(id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    processed_at   timestamptz
);
CREATE INDEX IF NOT EXISTS claims_status_idx ON claims(status);
CREATE INDEX IF NOT EXISTS claims_created_idx ON claims(created_at DESC);

CREATE TABLE IF NOT EXISTS photos (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id     uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    storage_key  text NOT NULL,
    sha256       text NOT NULL,
    content_type text NOT NULL,
    width        int NOT NULL,
    height       int NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (claim_id, sha256)
);

CREATE TABLE IF NOT EXISTS findings (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id      uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    photo_id      uuid NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    damage_class  text NOT NULL CHECK (damage_class IN
                  ('dent','scratch','crack','glass_shatter','lamp_broken','tire_flat')),
    score         real NOT NULL CHECK (score >= 0 AND score <= 1),
    severity      text NOT NULL CHECK (severity IN ('minor','moderate','severe')),
    bbox          jsonb NOT NULL,          -- {"x":0..1,"y":0..1,"w":0..1,"h":0..1} relative to image
    model_version text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS findings_claim_idx ON findings(claim_id);

CREATE TABLE IF NOT EXISTS drafts (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id       uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    body           jsonb NOT NULL,         -- DraftBody, see app/contracts.py
    clause_ids     text[] NOT NULL,        -- every clause the draft cites
    retrieved_ids  text[] NOT NULL,        -- every clause shown to the LLM
    generated_by   text NOT NULL CHECK (generated_by IN ('llm','template')),
    model_version  text NOT NULL,          -- vision model version
    prompt_version text NOT NULL,
    llm_model      text,
    latency_ms     int,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (claim_id, model_version, prompt_version)
);

CREATE TABLE IF NOT EXISTS decisions (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id   uuid NOT NULL UNIQUE REFERENCES claims(id) ON DELETE CASCADE,
    draft_id   uuid REFERENCES drafts(id),
    action     text NOT NULL CHECK (action IN ('approve','edit','reject')),
    edits      jsonb,                      -- edited DraftBody when action = 'edit'
    note       text,
    user_id    uuid NOT NULL REFERENCES users(id),
    at         timestamptz NOT NULL DEFAULT now()
);

-- Postgres-backed work queue (replaces RabbitMQ on the 4 GB server).
CREATE TABLE IF NOT EXISTS jobs (
    id         bigserial PRIMARY KEY,
    claim_id   uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    status     text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','dead')),
    attempts   int NOT NULL DEFAULT 0,
    run_after  timestamptz NOT NULL DEFAULT now(),
    locked_at  timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_ready_idx ON jobs(status, run_after);

-- Claim timeline for tracing (stage timings, versions, retrieved ids).
CREATE TABLE IF NOT EXISTS claim_events (
    id         bigserial PRIMARY KEY,
    claim_id   uuid NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    stage      text NOT NULL,              -- e.g. received, vision, retrieval, draft, validate, decision, error
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
    duration_ms int,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS claim_events_claim_idx ON claim_events(claim_id, at);

-- Policy clause index. Written only by the ingest script (app.rag.ingest).
CREATE TABLE IF NOT EXISTS policy_clauses (
    id             text PRIMARY KEY,       -- e.g. 'STD-2025-4.2'
    policy_version text NOT NULL,
    section        text NOT NULL,          -- e.g. '4.2'
    title          text NOT NULL,
    body           text NOT NULL,
    embedding      vector(768),            -- nomic-embed-text
    tsv            tsvector GENERATED ALWAYS AS
                   (to_tsvector('english', title || ' ' || body)) STORED,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS policy_clauses_version_idx ON policy_clauses(policy_version);
CREATE INDEX IF NOT EXISTS policy_clauses_tsv_idx ON policy_clauses USING gin(tsv);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version    text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
