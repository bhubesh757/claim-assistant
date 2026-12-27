// Mirrors docs/build-plan.md "HTTP API" and backend/app/contracts.py.

export type ClaimStatus =
  | "RECEIVED"
  | "PROCESSING"
  | "DRAFT"
  | "NEEDS_PHOTO"
  | "NEEDS_REVIEW"
  | "FAILED"
  | "APPROVED"
  | "REJECTED";

export const ALL_STATUSES: ClaimStatus[] = [
  "RECEIVED",
  "PROCESSING",
  "DRAFT",
  "NEEDS_REVIEW",
  "NEEDS_PHOTO",
  "FAILED",
  "APPROVED",
  "REJECTED",
];

export const ACTIVE_STATUSES: ClaimStatus[] = ["RECEIVED", "PROCESSING"];

export type DamageClass = "dent" | "scratch" | "crack" | "glass_shatter" | "lamp_broken" | "tire_flat";
export type Severity = "minor" | "moderate" | "severe";
export type Coverage = "covered" | "excluded" | "unclear";

export interface User {
  id: string;
  email: string;
  role: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export interface Policy {
  policy_no: string;
  policy_version: string;
  holder_name: string;
  vehicle: string;
}

export interface ClaimSummary {
  id: string;
  policy_no: string;
  status: ClaimStatus;
  status_reason: string | null;
  created_at: string;
  updated_at: string;
  photo_count: number;
  finding_count: number;
}

export interface BBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Photo {
  id: string;
  url: string;
  width: number;
  height: number;
}

export interface Finding {
  id: string;
  photo_id: string;
  damage_class: DamageClass;
  score: number;
  severity: Severity;
  bbox: BBox;
  model_version: string;
}

export interface DraftItem {
  finding_id: string;
  damage_class: DamageClass;
  severity: Severity;
  assessment: string;
  clause_ids: string[];
  coverage: Coverage;
}

export interface DraftBody {
  summary: string;
  items: DraftItem[];
  recommendation: string;
  caveats: string[];
}

export interface Draft {
  id: string;
  body: DraftBody;
  clause_ids: string[];
  retrieved_ids: string[];
  generated_by: "llm" | "template";
  model_version: string;
  prompt_version: string;
  llm_model: string | null;
  latency_ms: number;
  created_at: string;
}

export interface Clause {
  id: string;
  section: string;
  title: string;
  body: string;
}

export type DecisionAction = "approve" | "edit" | "reject";

export interface Decision {
  action: DecisionAction;
  edits: DraftBody | null;
  note: string | null;
  user_email: string;
  at: string;
}

export interface ClaimEvent {
  stage: string;
  detail: unknown;
  duration_ms: number | null;
  at: string;
}

export interface ClaimDetail {
  id: string;
  policy_no: string;
  policy_version: string;
  status: ClaimStatus;
  status_reason: string | null;
  description: string | null;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
  photos: Photo[];
  findings: Finding[];
  draft: Draft | null;
  clauses: Clause[];
  decision: Decision | null;
  events: ClaimEvent[];
}

export interface DecisionRequest {
  action: DecisionAction;
  edits?: DraftBody;
  note?: string;
}

export interface MetricsSummary {
  claims_by_status: Partial<Record<ClaimStatus, number>>;
  queue_depth: number;
  oldest_queued_s: number | null;
  dead_jobs: number;
  avg_processing_ms: number | null;
}

export interface Api {
  login(email: string, password: string): Promise<LoginResponse>;
  me(): Promise<User>;
  policies(): Promise<Policy[]>;
  listClaims(status?: ClaimStatus): Promise<ClaimSummary[]>;
  createClaim(policyNo: string, description: string, photos: File[]): Promise<{ id: string; status: ClaimStatus }>;
  getClaim(id: string): Promise<ClaimDetail>;
  photoBlob(claimId: string, photo: Photo): Promise<Blob>;
  decide(id: string, body: DecisionRequest): Promise<ClaimDetail>;
  retry(id: string): Promise<void>;
  metrics(): Promise<MetricsSummary>;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Upload limits; the server enforces its own (max_photos, max_upload_mb). */
export const MAX_PHOTOS = 8;
export const MAX_PHOTO_BYTES = 8 * 1024 * 1024;
export const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];
