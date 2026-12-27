import type { ClaimEvent } from "../api/types";
import { formatDate, formatMs, humanize } from "../format";

function describe(detail: unknown): string {
  if (detail == null) return "";
  if (typeof detail === "string") return detail;
  if (typeof detail !== "object") return String(detail);
  return Object.entries(detail as Record<string, unknown>)
    .map(([k, v]) => `${humanize(k)}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}`)
    .join(" · ");
}

export function Timeline({ events }: { events: ClaimEvent[] }) {
  return (
    <details className="card section timeline">
      <summary>
        <h2 className="h2-inline">Timeline</h2>
        <span className="muted small"> {events.length} {events.length === 1 ? "event" : "events"}</span>
      </summary>
      {events.length ? (
        <ol className="events">
          {events.map((e, i) => (
            <li key={i} className={e.stage === "error" ? "event-error" : undefined}>
              <div className="event-head">
                <span className="event-stage">{humanize(e.stage)}</span>
                {e.duration_ms != null && <span className="pill pill-neutral">{formatMs(e.duration_ms)}</span>}
                <time className="muted small" dateTime={e.at}>
                  {formatDate(e.at)}
                </time>
              </div>
              {describe(e.detail) && <p className="small muted event-detail">{describe(e.detail)}</p>}
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted small">No events yet.</p>
      )}
    </details>
  );
}
