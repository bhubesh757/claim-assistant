// In-memory fake API for development (VITE_MOCK=1). Implements the same
// contract as the real server so the UI can be built without a backend.
// Login: adjuster@demo.local / demo. Everything resets on page reload.
import { clearSession, getToken } from "../auth";
import {
  ApiError,
  MAX_PHOTOS,
  MAX_PHOTO_BYTES,
  type Api,
  type Clause,
  type ClaimDetail,
  type ClaimEvent,
  type ClaimStatus,
  type ClaimSummary,
  type DamageClass,
  type Draft,
  type DraftBody,
  type Finding,
  type Photo,
  type Policy,
  type Severity,
} from "./types";

const DEMO_EMAIL = "adjuster@demo.local";
const DEMO_PASSWORD = "demo";
const MOCK_TOKEN = "mock-token";
const VISION = "stub-0.1";

const POLICIES: Policy[] = [
  { policy_no: "POL-1001", policy_version: "STD-2025", holder_name: "A. Rivera (fictional)", vehicle: "2019 Hatchback" },
  { policy_no: "POL-1002", policy_version: "STD-2025", holder_name: "K. Osei (fictional)", vehicle: "2021 Saloon" },
  { policy_no: "POL-2001", policy_version: "PLUS-2025", holder_name: "M. Tanaka (fictional)", vehicle: "2022 SUV" },
  { policy_no: "POL-2002", policy_version: "PLUS-2025", holder_name: "S. Iyer (fictional)", vehicle: "2018 Estate" },
];

const CLAUSES: Record<string, Clause[]> = {
  "STD-2025": [
    { id: "STD-2025-4.1", section: "4.1", title: "Accidental body damage", body: "We cover accidental damage to the body of the insured vehicle, including dents and scratches, subject to the policy excess." },
    { id: "STD-2025-4.2", section: "4.2", title: "Lamps and mirrors", body: "Broken headlamps, tail lamps and mirror housings are covered as accidental damage when caused by a single identifiable event." },
    { id: "STD-2025-5.3", section: "5.3", title: "Glass", body: "Windscreen and window glass damage is not covered under the standard wording. Glass cover is available as an add-on (see PLUS wording)." },
    { id: "STD-2025-6.1", section: "6.1", title: "Wear and tear", body: "We do not cover wear and tear, gradual deterioration, or tyre damage caused by punctures, cuts or bursts unless the vehicle was also damaged." },
    { id: "STD-2025-8.4", section: "8.4", title: "Evidence of damage", body: "The insurer may request further photographs or an inspection before settling a claim where the damage cannot be assessed from the evidence provided." },
  ],
  "PLUS-2025": [
    { id: "PLUS-2025-4.1", section: "4.1", title: "Accidental body damage", body: "We cover accidental damage to the body of the insured vehicle, including dents, scratches and cracks to panels and bumpers." },
    { id: "PLUS-2025-4.2", section: "4.2", title: "Lamps and mirrors", body: "Broken lamps and mirrors are covered as accidental damage." },
    { id: "PLUS-2025-5.1", section: "5.1", title: "Glass cover", body: "Damage to windscreens, windows and sunroof glass is covered without affecting the no-claims discount." },
    { id: "PLUS-2025-5.4", section: "5.4", title: "Tyre cover", body: "Tyres damaged by accidental puncture or impact are covered up to two tyres per policy year." },
    { id: "PLUS-2025-8.4", section: "8.4", title: "Evidence of damage", body: "We may ask for more photographs or an inspection where the damage cannot be assessed from the evidence provided." },
  ],
};

interface Stored {
  detail: ClaimDetail;
  blobs: Map<string, Blob>;
  /** ms timestamp when processing started; null once finished. */
  queuedAt: number | null;
}

const claims = new Map<string, Stored>();

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms));
const uuid = () => crypto.randomUUID();
const iso = (t = Date.now()) => new Date(t).toISOString();

function requireAuth() {
  if (getToken() !== MOCK_TOKEN) {
    clearSession(); // same as the real client on 401
    throw new ApiError(401, "Not authenticated");
  }
}

function samplePhoto(hue: number, label: string): Blob {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800" viewBox="0 0 1200 800">
  <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="hsl(${hue},20%,82%)"/><stop offset="1" stop-color="hsl(${hue},15%,58%)"/></linearGradient></defs>
  <rect width="1200" height="800" fill="url(#g)"/>
  <rect y="600" width="1200" height="200" fill="hsl(${hue},8%,38%)"/>
  <path d="M200 560 L310 400 Q340 360 400 355 L780 355 Q840 360 880 400 L1000 520 Q1040 530 1040 570 L1040 610 L160 610 L160 580 Q160 562 200 560 Z" fill="hsl(${hue},45%,40%)"/>
  <path d="M340 410 L400 370 L590 370 L590 470 L300 470 Z M610 370 L770 370 L850 470 L610 470 Z" fill="hsl(${hue},25%,78%)" opacity=".85"/>
  <circle cx="330" cy="610" r="70" fill="#222"/><circle cx="330" cy="610" r="32" fill="#888"/>
  <circle cx="880" cy="610" r="70" fill="#222"/><circle cx="880" cy="610" r="32" fill="#888"/>
  <text x="40" y="70" font-family="sans-serif" font-size="36" fill="#1b2430" opacity=".7">${label}</text>
</svg>`;
  return new Blob([svg], { type: "image/svg+xml" });
}

// Deterministic pseudo-random numbers so the same claim looks the same.
function rng(seed: number) {
  let s = seed >>> 0 || 1;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}

const CLASSES: DamageClass[] = ["dent", "scratch", "crack", "glass_shatter", "lamp_broken", "tire_flat"];
const SEVERITIES: Severity[] = ["minor", "moderate", "severe"];

function makeFindings(photos: Photo[], seed: number, lowConfidence = false): Finding[] {
  const r = rng(seed);
  const out: Finding[] = [];
  photos.forEach((p, i) => {
    const n = 1 + Math.floor(r() * 2);
    for (let k = 0; k < n; k++) {
      const w = 0.12 + r() * 0.22;
      const h = 0.1 + r() * 0.2;
      out.push({
        id: uuid(),
        photo_id: p.id,
        damage_class: CLASSES[Math.floor(r() * CLASSES.length)],
        severity: SEVERITIES[Math.floor(r() * 3)],
        score: lowConfidence && i === 0 && k === 0 ? 0.41 : Math.round((0.6 + r() * 0.37) * 100) / 100,
        bbox: { x: 0.1 + r() * (0.8 - w), y: 0.35 + r() * (0.5 - h), w, h },
        model_version: VISION,
      });
    }
  });
  return out;
}

function clauseFor(cls: DamageClass, version: string): { id: string; coverage: "covered" | "excluded" | "unclear" } {
  const plus = version.startsWith("PLUS");
  const p = plus ? "PLUS-2025" : "STD-2025";
  switch (cls) {
    case "dent":
    case "scratch":
    case "crack":
      return { id: `${p}-4.1`, coverage: "covered" };
    case "lamp_broken":
      return { id: `${p}-4.2`, coverage: "covered" };
    case "glass_shatter":
      return plus ? { id: "PLUS-2025-5.1", coverage: "covered" } : { id: "STD-2025-5.3", coverage: "excluded" };
    case "tire_flat":
      return plus ? { id: "PLUS-2025-5.4", coverage: "covered" } : { id: "STD-2025-6.1", coverage: "unclear" };
  }
}

function makeDraft(findings: Finding[], version: string, template: boolean): { draft: Draft; clauses: Clause[] } {
  const items = findings.map((f) => {
    const c = clauseFor(f.damage_class, version);
    return {
      finding_id: f.id,
      damage_class: f.damage_class,
      severity: f.severity,
      assessment: template
        ? `${f.severity} ${f.damage_class.replace("_", " ")} detected (score ${f.score.toFixed(2)}).`
        : `The photo shows ${f.severity} ${f.damage_class.replace("_", " ")} damage, consistent with a single impact. Clause ${c.id} applies.`,
      clause_ids: [c.id],
      coverage: c.coverage,
    };
  });
  const clauses = CLAUSES[version] ?? CLAUSES["STD-2025"];
  const clauseIds = [...new Set(items.flatMap((i) => i.clause_ids))];
  const body: DraftBody = {
    summary: template
      ? `${findings.length} finding(s) detected. The language model draft failed validation, so this note was built from a template.`
      : `Photos show ${findings.length} area(s) of damage. Most items fall under accidental damage cover; see each item for the clause relied on.`,
    items,
    recommendation: items.some((i) => i.coverage !== "covered")
      ? "Approve the covered items; confirm the excluded or unclear items with the policyholder before settling."
      : "Covered under the policy wording cited. Proceed to repair estimate.",
    caveats: [
      "Findings come from a stub vision model; confirm every item against the photos.",
      ...(items.some((i) => i.coverage === "unclear") ? ["At least one item's coverage is unclear from the wording."] : []),
    ],
  };
  return {
    clauses,
    draft: {
      id: uuid(),
      body,
      clause_ids: clauseIds,
      retrieved_ids: clauses.map((c) => c.id),
      generated_by: template ? "template" : "llm",
      model_version: VISION,
      prompt_version: "draft-v1",
      llm_model: template ? null : "qwen3.5:2b",
      latency_ms: template ? 12 : 4870,
      created_at: iso(),
    },
  };
}

type Outcome = "DRAFT" | "NEEDS_REVIEW" | "NEEDS_PHOTO" | "FAILED";

function finish(s: Stored, outcome: Outcome, at = Date.now()) {
  const d = s.detail;
  const events: ClaimEvent[] = [
    { stage: "received", detail: { photos: d.photos.length }, duration_ms: null, at: iso(at - 4000) },
    { stage: "processing", detail: null, duration_ms: null, at: iso(at - 3000) },
  ];
  d.findings = [];
  d.draft = null;
  d.clauses = [];
  if (outcome === "FAILED") {
    events.push({ stage: "error", detail: { error: "TimeoutError: vision step timed out", attempt: 3 }, duration_ms: null, at: iso(at) });
    d.status_reason = "Processing failed after 3 attempts.";
  } else if (outcome === "NEEDS_PHOTO") {
    events.push({ stage: "vision", detail: { findings: 0 }, duration_ms: 310, at: iso(at - 2000) });
    d.status_reason = "No damage found on any photo. Ask for clearer photos of the damaged area.";
  } else {
    const low = outcome === "NEEDS_REVIEW";
    d.findings = makeFindings(d.photos, d.id.charCodeAt(0) * 31 + d.photos.length, low);
    events.push({ stage: "vision", detail: { findings: d.findings.length, model_version: VISION }, duration_ms: 420, at: iso(at - 2200) });
    const { draft, clauses } = makeDraft(d.findings, d.policy_version, low);
    events.push({ stage: "retrieval", detail: { ids: draft.retrieved_ids }, duration_ms: 95, at: iso(at - 1700) });
    events.push({ stage: "draft", detail: { generated_by: draft.generated_by, valid: !low }, duration_ms: draft.latency_ms, at: iso(at - 200) });
    d.draft = draft;
    d.clauses = clauses;
    d.status_reason = low ? "Low-confidence finding (score 0.41) and the model draft failed validation." : null;
  }
  d.events = events;
  d.status = outcome;
  d.processed_at = iso(at);
  d.updated_at = iso(at);
  s.queuedAt = null;
}

/** Moves a queued claim along: RECEIVED (0-2 s) -> PROCESSING (2-5 s) -> outcome. */
function advance(s: Stored) {
  if (s.queuedAt === null) return;
  const age = Date.now() - s.queuedAt;
  const d = s.detail;
  if (age < 2000) return;
  if (age < 5000) {
    if (d.status !== "PROCESSING") {
      d.status = "PROCESSING";
      d.updated_at = iso();
      d.events = [...d.events, { stage: "processing", detail: null, duration_ms: null, at: iso() }];
    }
    return;
  }
  const text = (d.description ?? "").toLowerCase();
  const outcome: Outcome = text.includes("fail")
    ? "FAILED"
    : text.includes("blank")
      ? "NEEDS_PHOTO"
      : text.includes("review")
        ? "NEEDS_REVIEW"
        : "DRAFT";
  finish(s, outcome);
}

function newClaim(policy: Policy, description: string | null, blobs: Blob[], createdAt = Date.now()): Stored {
  const id = uuid();
  const photos: Photo[] = blobs.map(() => ({ id: uuid(), url: "", width: 1200, height: 800 }));
  photos.forEach((p) => (p.url = `/claims/${id}/photos/${p.id}`));
  const s: Stored = {
    queuedAt: createdAt,
    blobs: new Map(photos.map((p, i) => [p.id, blobs[i]])),
    detail: {
      id,
      policy_no: policy.policy_no,
      policy_version: policy.policy_version,
      status: "RECEIVED",
      status_reason: null,
      description,
      created_at: iso(createdAt),
      updated_at: iso(createdAt),
      processed_at: null,
      photos,
      findings: [],
      draft: null,
      clauses: [],
      decision: null,
      events: [{ stage: "received", detail: { photos: photos.length }, duration_ms: null, at: iso(createdAt) }],
    },
  };
  claims.set(id, s);
  return s;
}

// Seed data: one claim per interesting state.
(function seed() {
  const h = 3600_000;
  const now = Date.now();
  const mk = (pi: number, desc: string, n: number, ageH: number, outcome: Outcome | null) => {
    const blobs = Array.from({ length: n }, (_, i) => samplePhoto(200 + pi * 40 + i * 25, `Sample photo ${i + 1} (mock)`));
    const s = newClaim(POLICIES[pi], desc, blobs, now - ageH * h);
    if (outcome) finish(s, outcome, now - ageH * h + 6000);
    return s;
  };
  const approved = mk(1, "Reversed into a bollard in a car park. Rear bumper and tail lamp.", 2, 50, "DRAFT");
  approved.detail.status = "APPROVED";
  approved.detail.decision = { action: "approve", edits: null, note: null, user_email: DEMO_EMAIL, at: iso(now - 48 * h) };
  mk(3, "Front tyre and windscreen damaged by debris on the motorway.", 1, 26, "FAILED");
  mk(0, "Photos taken at night.", 1, 20, "NEEDS_PHOTO");
  mk(2, "Hail storm, several dents on the bonnet and roof. Please review.", 2, 5, "NEEDS_REVIEW");
  mk(0, "Side swiped while parked on the street. Driver door and mirror.", 3, 1, "DRAFT");
})();

function summary(s: Stored): ClaimSummary {
  const d = s.detail;
  return {
    id: d.id,
    policy_no: d.policy_no,
    status: d.status,
    status_reason: d.status_reason,
    created_at: d.created_at,
    updated_at: d.updated_at,
    photo_count: d.photos.length,
    finding_count: d.findings.length,
  };
}

function get(id: string): Stored {
  const s = claims.get(id);
  if (!s) throw new ApiError(404, "Claim not found");
  advance(s);
  return s;
}

const clone = <T>(v: T): T => structuredClone(v);

export const mockApi: Api = {
  async login(email, password) {
    await delay(400);
    if (email.trim().toLowerCase() !== DEMO_EMAIL || password !== DEMO_PASSWORD) {
      throw new ApiError(401, "Wrong email or password. (Mock mode: adjuster@demo.local / demo)");
    }
    return { access_token: MOCK_TOKEN, token_type: "bearer", user: { id: "u-1", email: DEMO_EMAIL, role: "adjuster" } };
  },
  async me() {
    await delay();
    requireAuth();
    return { id: "u-1", email: DEMO_EMAIL, role: "adjuster" };
  },
  async policies() {
    await delay();
    requireAuth();
    return clone(POLICIES);
  },
  async listClaims(status?: ClaimStatus) {
    await delay();
    requireAuth();
    claims.forEach(advance);
    return [...claims.values()]
      .filter((s) => !status || s.detail.status === status)
      .sort((a, b) => b.detail.created_at.localeCompare(a.detail.created_at))
      .slice(0, 50)
      .map(summary);
  },
  async createClaim(policyNo, description, photos) {
    await delay(700);
    requireAuth();
    const policy = POLICIES.find((p) => p.policy_no === policyNo);
    if (!policy) throw new ApiError(404, `Unknown policy ${policyNo}`);
    if (photos.length < 1 || photos.length > MAX_PHOTOS) throw new ApiError(400, `Send between 1 and ${MAX_PHOTOS} photos.`);
    if (photos.some((p) => p.size > MAX_PHOTO_BYTES)) throw new ApiError(413, "A photo is larger than 8 MB.");
    const s = newClaim(policy, description.trim() || null, photos);
    return { id: s.detail.id, status: s.detail.status };
  },
  async getClaim(id) {
    await delay();
    requireAuth();
    return clone(get(id).detail);
  },
  async photoBlob(claimId, photo) {
    await delay(150);
    requireAuth();
    const b = get(claimId).blobs.get(photo.id);
    if (!b) throw new ApiError(404, "Photo not found");
    return b;
  },
  async decide(id, body) {
    await delay(500);
    requireAuth();
    const s = get(id);
    const d = s.detail;
    if (d.decision) throw new ApiError(409, "This claim has already been decided.");
    if (d.status !== "DRAFT" && d.status !== "NEEDS_REVIEW") throw new ApiError(409, `Cannot decide a claim in status ${d.status}.`);
    if (body.action === "edit" && !body.edits) throw new ApiError(422, "edits are required for action 'edit'");
    d.decision = { action: body.action, edits: body.edits ?? null, note: body.note ?? null, user_email: DEMO_EMAIL, at: iso() };
    d.status = body.action === "reject" ? "REJECTED" : "APPROVED";
    d.updated_at = iso();
    d.events = [...d.events, { stage: "decision", detail: { action: body.action }, duration_ms: null, at: iso() }];
    return clone(d);
  },
  async retry(id) {
    await delay(300);
    requireAuth();
    const s = get(id);
    if (s.detail.status !== "FAILED" && s.detail.status !== "NEEDS_REVIEW") {
      throw new ApiError(409, `Cannot retry a claim in status ${s.detail.status}.`);
    }
    s.detail.status = "RECEIVED";
    s.detail.status_reason = null;
    // Strip outcome words so the retried mock claim reaches DRAFT.
    s.detail.description = (s.detail.description ?? "").replace(/fail|review|blank/gi, "").trim() || null;
    s.detail.events = [...s.detail.events, { stage: "retry", detail: null, duration_ms: null, at: iso() }];
    s.detail.updated_at = iso();
    s.queuedAt = Date.now();
  },
  async metrics() {
    await delay();
    requireAuth();
    claims.forEach(advance);
    const by: Partial<Record<ClaimStatus, number>> = {};
    let oldest: number | null = null;
    for (const s of claims.values()) {
      by[s.detail.status] = (by[s.detail.status] ?? 0) + 1;
      if (s.queuedAt !== null) oldest = Math.max(oldest ?? 0, (Date.now() - s.queuedAt) / 1000);
    }
    return {
      claims_by_status: by,
      queue_depth: (by.RECEIVED ?? 0) + (by.PROCESSING ?? 0),
      oldest_queued_s: oldest,
      dead_jobs: by.FAILED ?? 0,
      avg_processing_ms: 5400,
    };
  },
};
