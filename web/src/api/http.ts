import { clearSession, getToken } from "../auth";
import {
  ApiError,
  type Api,
  type ClaimDetail,
  type ClaimStatus,
  type ClaimSummary,
  type DecisionRequest,
  type LoginResponse,
  type MetricsSummary,
  type Photo,
  type Policy,
  type User,
} from "./types";

export const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8700").replace(/\/+$/, "");

function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail) return detail;
  // FastAPI validation errors: [{loc, msg, type}]
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : ""))
      .filter(Boolean);
    if (msgs.length) return msgs.join("; ");
  }
  return fallback;
}

async function request(path: string, init: RequestInit = {}, auth = true): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (auth && token) headers.set("Authorization", `Bearer ${token}`);
  const url = /^https?:\/\//.test(path) ? path : `${API_URL}${path}`;
  let res: Response;
  try {
    res = await fetch(url, { ...init, headers });
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_URL}. Check your connection or try again shortly.`);
  }
  if (res.ok) return res;
  if (res.status === 401 && auth) {
    clearSession(); // App sends the user back to the login screen.
  }
  let detail: unknown;
  try {
    detail = (await res.json())?.detail;
  } catch {
    /* not JSON */
  }
  const fallback = res.status === 413 ? "Upload too large." : `Request failed (HTTP ${res.status}).`;
  throw new ApiError(res.status, detailToMessage(detail, fallback));
}

async function json<T>(path: string, init?: RequestInit, auth = true): Promise<T> {
  const res = await request(path, init, auth);
  return (await res.json()) as T;
}

function jsonBody(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export const httpApi: Api = {
  login: (email, password) => json<LoginResponse>("/auth/login", jsonBody({ email, password }), false),
  me: () => json<User>("/me"),
  policies: () => json<Policy[]>("/policies"),
  listClaims: (status?: ClaimStatus) => {
    const q = new URLSearchParams({ limit: "50" });
    if (status) q.set("status", status);
    return json<ClaimSummary[]>(`/claims?${q}`);
  },
  createClaim: (policyNo, description, photos) => {
    const fd = new FormData();
    fd.append("policy_no", policyNo);
    if (description.trim()) fd.append("description", description.trim());
    photos.forEach((p) => fd.append("photos", p, p.name));
    return json("/claims", { method: "POST", body: fd });
  },
  getClaim: (id) => json<ClaimDetail>(`/claims/${encodeURIComponent(id)}`),
  photoBlob: async (claimId, photo: Photo) => {
    const path = photo.url || `/claims/${encodeURIComponent(claimId)}/photos/${encodeURIComponent(photo.id)}`;
    const res = await request(path);
    return res.blob();
  },
  decide: (id, body: DecisionRequest) => json<ClaimDetail>(`/claims/${encodeURIComponent(id)}/decision`, jsonBody(body)),
  retry: async (id) => {
    await request(`/claims/${encodeURIComponent(id)}/retry`, { method: "POST" });
  },
  metrics: () => json<MetricsSummary>("/metrics/summary"),
};
