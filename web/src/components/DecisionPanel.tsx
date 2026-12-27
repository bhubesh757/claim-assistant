import { useState } from "react";
import type { ClaimDetail, DecisionRequest } from "../api/types";
import { formatDate } from "../format";

const ACTION_LABEL = { approve: "Approved", edit: "Approved with edits", reject: "Rejected" } as const;

export function DecisionPanel({
  claim,
  busy,
  error,
  editing,
  onEdit,
  onDecide,
}: {
  claim: ClaimDetail;
  busy: boolean;
  error: string | null;
  editing: boolean;
  onEdit: () => void;
  onDecide: (req: DecisionRequest) => void;
}) {
  const [mode, setMode] = useState<"idle" | "approve" | "reject">("idle");
  const [note, setNote] = useState("");
  const d = claim.decision;

  if (d) {
    return (
      <section className={`card section decision decision-${d.action}`} aria-labelledby="dec-h">
        <h2 id="dec-h">Decision</h2>
        <p className="decision-result">{ACTION_LABEL[d.action]}</p>
        <p className="small muted">
          by {d.user_email} on {formatDate(d.at)}
        </p>
        {d.note && <p className="decision-note">“{d.note}”</p>}
      </section>
    );
  }

  const open = claim.status === "DRAFT" || claim.status === "NEEDS_REVIEW";
  const reason = open
    ? null
    : claim.status === "RECEIVED" || claim.status === "PROCESSING"
      ? "Available once the draft is ready."
      : claim.status === "NEEDS_PHOTO"
        ? "No damage was found, so there is nothing to decide. Ask for better photos and submit a new claim."
        : claim.status === "FAILED"
          ? "Processing failed. Retry the claim to get a draft."
          : "This claim cannot be decided.";

  return (
    <section className="card section decision" aria-labelledby="dec-h">
      <h2 id="dec-h">Your decision</h2>
      <p className="small muted">Nothing is approved until you choose here.</p>
      {reason && <p className="small">{reason}</p>}

      {mode === "idle" && (
        <div className="decision-actions">
          <button type="button" className="btn btn-primary" disabled={!open || busy || editing} onClick={() => setMode("approve")}>
            Approve
          </button>
          <button type="button" className="btn btn-secondary" disabled={!open || busy || editing || !claim.draft} onClick={onEdit}>
            Edit
          </button>
          <button type="button" className="btn btn-danger-outline" disabled={!open || busy || editing} onClick={() => setMode("reject")}>
            Reject
          </button>
        </div>
      )}
      {editing && <p className="small">Editing the draft. Save or cancel in the editor.</p>}

      {mode !== "idle" && (
        <form
          className="decision-confirm"
          onSubmit={(e) => {
            e.preventDefault();
            if (mode === "reject" && !note.trim()) return;
            onDecide({ action: mode, ...(note.trim() ? { note: note.trim() } : {}) });
          }}
        >
          <div className="field">
            <label htmlFor="dec-note">
              {mode === "reject" ? "Reason for rejecting" : "Note"}{" "}
              {mode === "approve" && <span className="optional">(optional)</span>}
            </label>
            <textarea id="dec-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} required={mode === "reject"} autoFocus />
          </div>
          <div className="form-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setMode("idle")} disabled={busy}>
              Cancel
            </button>
            {mode === "approve" ? (
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? "Approving..." : "Approve draft as written"}
              </button>
            ) : (
              <button type="submit" className="btn btn-danger" disabled={busy || !note.trim()}>
                {busy ? "Rejecting..." : "Reject claim"}
              </button>
            )}
          </div>
        </form>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
