import { useState, type FormEvent } from "react";
import type { Coverage, DraftBody, Finding } from "../api/types";
import { humanize } from "../format";
import { findingNumbers } from "./Photos";

const COVERAGES: Coverage[] = ["covered", "excluded", "unclear"];

export function DraftEditor({
  initial,
  findings,
  busy,
  onSave,
  onCancel,
}: {
  initial: DraftBody;
  findings: Finding[];
  busy: boolean;
  onSave: (body: DraftBody, note: string) => void;
  onCancel: () => void;
}) {
  const [body, setBody] = useState<DraftBody>(() => structuredClone(initial));
  const [caveats, setCaveats] = useState(initial.caveats.join("\n"));
  const [note, setNote] = useState("");
  const nums = findingNumbers(findings);
  const empty = !body.summary.trim() || !body.recommendation.trim() || body.items.some((i) => !i.assessment.trim());

  function setItem(i: number, patch: Partial<DraftBody["items"][number]>) {
    setBody((b) => ({ ...b, items: b.items.map((it, j) => (j === i ? { ...it, ...patch } : it)) }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (empty) return;
    onSave(
      {
        ...body,
        summary: body.summary.trim(),
        recommendation: body.recommendation.trim(),
        items: body.items.map((it) => ({ ...it, assessment: it.assessment.trim() })),
        caveats: caveats
          .split("\n")
          .map((c) => c.trim())
          .filter(Boolean),
      },
      note.trim(),
    );
  }

  return (
    <form className="editor" onSubmit={submit} aria-label="Edit draft note">
      <div className="field">
        <label htmlFor="ed-summary">Summary</label>
        <textarea id="ed-summary" rows={3} value={body.summary} onChange={(e) => setBody({ ...body, summary: e.target.value })} required />
      </div>

      {body.items.map((it, i) => (
        <fieldset key={`${it.finding_id}-${i}`} className="editor-item">
          <legend>
            {nums.has(it.finding_id) ? `#${nums.get(it.finding_id)} ` : ""}
            {humanize(it.damage_class)}, {it.severity}
            <span className="muted small"> · cites {it.clause_ids.join(", ") || "nothing"}</span>
          </legend>
          <div className="field">
            <label htmlFor={`ed-assess-${i}`}>Assessment</label>
            <textarea id={`ed-assess-${i}`} rows={2} value={it.assessment} onChange={(e) => setItem(i, { assessment: e.target.value })} required />
          </div>
          <div className="field field-inline">
            <label htmlFor={`ed-cov-${i}`}>Coverage</label>
            <select id={`ed-cov-${i}`} value={it.coverage} onChange={(e) => setItem(i, { coverage: e.target.value as Coverage })}>
              {COVERAGES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        </fieldset>
      ))}

      <div className="field">
        <label htmlFor="ed-rec">Recommendation</label>
        <textarea id="ed-rec" rows={2} value={body.recommendation} onChange={(e) => setBody({ ...body, recommendation: e.target.value })} required />
      </div>
      <div className="field">
        <label htmlFor="ed-cav">Caveats</label>
        <textarea id="ed-cav" rows={3} value={caveats} onChange={(e) => setCaveats(e.target.value)} aria-describedby="ed-cav-help" />
        <p id="ed-cav-help" className="hint">One caveat per line.</p>
      </div>
      <div className="field">
        <label htmlFor="ed-note">
          Note for the record <span className="optional">(optional)</span>
        </label>
        <input id="ed-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why you changed the draft" />
      </div>
      {empty && <p className="field-error">Summary, recommendation and every assessment need some text.</p>}
      <div className="form-actions">
        <button type="button" className="btn btn-ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" disabled={busy || empty}>
          {busy ? "Saving..." : "Save edits and approve"}
        </button>
      </div>
    </form>
  );
}
