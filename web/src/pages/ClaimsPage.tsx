import { useState } from "react";
import { api } from "../api";
import { ACTIVE_STATUSES, ALL_STATUSES, type ClaimStatus, type MetricsSummary } from "../api/types";
import { Empty, ErrorBox, Loading } from "../components/Feedback";
import { StatusBadge } from "../components/StatusBadge";
import { STATUS_LABEL, formatAgo, formatDate, formatMs, formatSeconds, shortId } from "../format";
import { href, navigate } from "../router";
import { useResource } from "../useAsync";

export function ClaimsPage() {
  const [status, setStatus] = useState<ClaimStatus | null>(null);
  const claims = useResource(() => api.listClaims(status ?? undefined), [status], {
    poll: (d) => !!d?.some((c) => ACTIVE_STATUSES.includes(c.status)),
  });
  const metrics = useResource(() => api.metrics(), [], {
    poll: (m) => !!m && m.queue_depth > 0,
  });
  const live = !!claims.data?.some((c) => ACTIVE_STATUSES.includes(c.status));

  return (
    <>
      <div className="page-head">
        <div>
          <h1 tabIndex={-1}>Claims</h1>
          <p className="muted">Newest first. Open a claim to review its findings and draft note.</p>
        </div>
        <a className="btn btn-primary" href={href("/new")}>
          New claim
        </a>
      </div>

      <QueueSummary m={metrics.data} error={metrics.error} />

      <div className="chips" role="group" aria-label="Filter by status">
        <button type="button" className="chip" aria-pressed={status === null} onClick={() => setStatus(null)}>
          All
        </button>
        {ALL_STATUSES.map((s) => (
          <button key={s} type="button" className="chip" aria-pressed={status === s} onClick={() => setStatus(s)}>
            {STATUS_LABEL[s]}
            {metrics.data?.claims_by_status[s] ? <span className="chip-count">{metrics.data.claims_by_status[s]}</span> : null}
          </button>
        ))}
      </div>

      {live && (
        <p className="live-note" role="status">
          <span className="spinner spinner-sm" aria-hidden="true" /> Some claims are still processing. This list refreshes every 3 seconds.
        </p>
      )}

      {claims.loading && !claims.data ? (
        <Loading label="Loading claims" />
      ) : claims.error && !claims.data ? (
        <ErrorBox title="Could not load claims" message={claims.error} onRetry={() => claims.reload()} />
      ) : !claims.data?.length ? (
        <Empty title={status ? `No claims with status "${STATUS_LABEL[status]}".` : "No claims yet."}>
          {status ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setStatus(null)}>
              Show all claims
            </button>
          ) : (
            <a className="btn btn-primary btn-sm" href={href("/new")}>
              Start a claim
            </a>
          )}
        </Empty>
      ) : (
        <div className="card table-card">
          {claims.error && <p className="inline-warn">Refresh failed: {claims.error}</p>}
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Claim</th>
                <th scope="col">Policy</th>
                <th scope="col">Status</th>
                <th scope="col" className="num">Photos</th>
                <th scope="col" className="num">Findings</th>
                <th scope="col">Created</th>
                <th scope="col">Updated</th>
              </tr>
            </thead>
            <tbody>
              {claims.data.map((c) => (
                <tr key={c.id} className="row-link" onClick={() => navigate(`/claims/${c.id}`)}>
                  <td>
                    <a className="mono" href={href(`/claims/${c.id}`)} onClick={(e) => e.stopPropagation()}>
                      {shortId(c.id)}
                    </a>
                  </td>
                  <td>{c.policy_no}</td>
                  <td>
                    <StatusBadge status={c.status} />
                    {c.status_reason && <div className="cell-reason" title={c.status_reason}>{c.status_reason}</div>}
                  </td>
                  <td className="num">{c.photo_count}</td>
                  <td className="num">{c.finding_count}</td>
                  <td title={c.created_at}>{formatDate(c.created_at)}</td>
                  <td title={formatDate(c.updated_at)}>{formatAgo(c.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function QueueSummary({ m, error }: { m: MetricsSummary | null; error: string | null }) {
  if (error && !m) return <p className="muted small">Queue summary unavailable: {error}</p>;
  if (!m) return null;
  return (
    <dl className="stats" aria-label="Queue summary">
      <div className="stat">
        <dt>In queue</dt>
        <dd>{m.queue_depth}</dd>
      </div>
      <div className="stat">
        <dt>Oldest waiting</dt>
        <dd>{m.queue_depth ? formatSeconds(m.oldest_queued_s) : "-"}</dd>
      </div>
      <div className="stat">
        <dt>Avg processing</dt>
        <dd>{formatMs(m.avg_processing_ms)}</dd>
      </div>
      <div className={`stat${m.dead_jobs ? " stat-warn" : ""}`}>
        <dt>Dead jobs</dt>
        <dd>{m.dead_jobs}</dd>
      </div>
    </dl>
  );
}
