import { useState } from "react";
import { api } from "../api";
import { ACTIVE_STATUSES, type DecisionRequest } from "../api/types";
import { ClausesPanel } from "../components/ClauseRef";
import { DecisionPanel } from "../components/DecisionPanel";
import { DraftEditor } from "../components/DraftEditor";
import { DraftMeta, DraftNote } from "../components/DraftNote";
import { Empty, ErrorBox, Loading } from "../components/Feedback";
import { FindingsList, Photos } from "../components/Photos";
import { StatusBadge } from "../components/StatusBadge";
import { Timeline } from "../components/Timeline";
import { errorMessage, formatDate, shortId } from "../format";
import { href } from "../router";
import { useResource } from "../useAsync";

export function ClaimPage({ id }: { id: string }) {
  const claim = useResource(() => api.getClaim(id), [id], {
    poll: (c) => !!c && ACTIVE_STATUSES.includes(c.status),
  });
  const [active, setActive] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  if (claim.loading && !claim.data) return <Loading label="Loading claim" />;
  if (claim.error && !claim.data)
    return (
      <>
        <p className="crumb">
          <a href={href("/")}>← Claims</a>
        </p>
        <ErrorBox title="Could not load this claim" message={claim.error} onRetry={() => claim.reload()} />
      </>
    );
  const c = claim.data;
  if (!c) return null;

  const processing = ACTIVE_STATUSES.includes(c.status);
  const canRetry = (c.status === "FAILED" || c.status === "NEEDS_REVIEW") && !c.decision;
  const draft = c.draft;
  const shownBody = c.decision?.edits ?? draft?.body ?? null;
  const reviewWarning = c.status === "NEEDS_REVIEW" || draft?.generated_by === "template";

  async function decide(req: DecisionRequest) {
    setBusy(true);
    setActionError(null);
    try {
      const updated = await api.decide(id, req);
      claim.setData(updated);
      setEditing(false);
    } catch (e) {
      setActionError(errorMessage(e));
      // A 409 means someone else decided or the state moved on; show the latest.
      claim.reload(true);
    } finally {
      setBusy(false);
    }
  }

  async function retry() {
    setBusy(true);
    setActionError(null);
    try {
      await api.retry(id);
      await claim.reload(true);
    } catch (e) {
      setActionError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p className="crumb">
        <a href={href("/")}>← Claims</a>
      </p>
      <div className="page-head claim-head">
        <div>
          <h1 tabIndex={-1}>
            Claim <span className="mono">{shortId(c.id)}</span> <StatusBadge status={c.status} />
          </h1>
          <p className="muted">
            Policy <strong>{c.policy_no}</strong> · wording {c.policy_version} · created {formatDate(c.created_at)}
            {c.processed_at && <> · processed {formatDate(c.processed_at)}</>}
          </p>
          {c.status_reason && <p className="status-reason">{c.status_reason}</p>}
        </div>
        {canRetry && (
          <button type="button" className="btn btn-secondary" onClick={retry} disabled={busy}>
            {busy ? "Working..." : "Retry processing"}
          </button>
        )}
      </div>

      {processing && (
        <div className="alert alert-progress" role="status">
          <span className="spinner" aria-hidden="true" />
          <div>
            <strong>{c.status === "RECEIVED" ? "Waiting in the queue" : "Detecting damage and drafting the note"}</strong>
            <p>This page updates every 3 seconds. You can leave and come back.</p>
          </div>
        </div>
      )}
      {claim.error && <p className="inline-warn">Refresh failed: {claim.error}</p>}
      {actionError && !editing && <ErrorBox title="That did not work" message={actionError} />}

      <div className="claim-grid">
        <div className="claim-main">
          <section className="card section" aria-labelledby="photos-h">
            <h2 id="photos-h">Photos and findings</h2>
            <Photos claimId={c.id} photos={c.photos} findings={c.findings} active={active} setActive={setActive} />
            {c.findings.length > 0 ? (
              <FindingsList findings={c.findings} active={active} setActive={setActive} />
            ) : (
              !processing && <p className="muted">No damage findings on these photos.</p>
            )}
          </section>

          <section className="card section" aria-labelledby="draft-h">
            <div className="section-head">
              <h2 id="draft-h">{c.decision?.edits ? "Claim note (edited by adjuster)" : "Draft claim note"}</h2>
              {draft && !editing && <span className="pill pill-neutral">{draft.generated_by === "llm" ? "AI draft" : "Template draft"}</span>}
            </div>
            {reviewWarning && draft && !c.decision && (
              <div className="alert alert-warn" role="note">
                <div>
                  <strong>Review this draft carefully</strong>
                  <p>
                    {draft.generated_by === "template"
                      ? "The language model draft failed validation or timed out, so this note was built from a template. "
                      : ""}
                    {c.status === "NEEDS_REVIEW" && (c.status_reason ?? "The system flagged this claim for review.")}
                  </p>
                </div>
              </div>
            )}
            {!draft ? (
              processing ? (
                <Loading label="Drafting" />
              ) : (
                <Empty title="No draft for this claim.">
                  <p className="small muted">
                    {c.status === "NEEDS_PHOTO" ? "No damage was detected, so no note was drafted." : "Drafting did not complete."}
                  </p>
                </Empty>
              )
            ) : editing ? (
              <>
                <DraftEditor
                  initial={draft.body}
                  findings={c.findings}
                  busy={busy}
                  onCancel={() => {
                    setEditing(false);
                    setActionError(null);
                  }}
                  onSave={(edits, note) => decide({ action: "edit", edits, ...(note ? { note } : {}) })}
                />
                {actionError && <ErrorBox title="Edits not saved" message={actionError} />}
              </>
            ) : (
              shownBody && <DraftNote body={shownBody} clauses={c.clauses} findings={c.findings} />
            )}
            {draft && <DraftMeta draft={draft} />}
          </section>
        </div>

        <aside className="claim-side" aria-label="Decision and context">
          <DecisionPanel
            claim={c}
            busy={busy}
            error={editing ? null : actionError}
            editing={editing}
            onEdit={() => {
              setActionError(null);
              setEditing(true);
            }}
            onDecide={decide}
          />

          {c.description && (
            <section className="card section" aria-labelledby="desc-h">
              <h2 id="desc-h">Adjuster's description</h2>
              <p className="draft-text">{c.description}</p>
            </section>
          )}

          <section className="card section" aria-labelledby="cl-h">
            <h2 id="cl-h">Retrieved clauses</h2>
            <p className="small muted">Clauses the drafting step was given, from wording {c.policy_version}.</p>
            <ClausesPanel clauses={c.clauses} cited={draft?.clause_ids ?? []} />
          </section>

          <Timeline events={c.events} />
        </aside>
      </div>
    </>
  );
}
