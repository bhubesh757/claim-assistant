import type { ClaimStatus } from "./api/types";

const dt = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : dt.format(d);
}

export function formatAgo(iso: string): string {
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (Number.isNaN(s)) return iso;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return formatDate(iso);
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return "-";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
}

export function formatSeconds(s: number | null | undefined): string {
  if (s == null) return "-";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

export const shortId = (id: string) => id.slice(0, 8);

export const humanize = (s: string) => s.replace(/_/g, " ");

export const STATUS_LABEL: Record<ClaimStatus, string> = {
  RECEIVED: "Received",
  PROCESSING: "Processing",
  DRAFT: "Draft ready",
  NEEDS_PHOTO: "Needs photos",
  NEEDS_REVIEW: "Needs review",
  FAILED: "Failed",
  APPROVED: "Approved",
  REJECTED: "Rejected",
};

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
