import { useId, useState } from "react";
import type { Clause } from "../api/types";

/** A cited clause id that reveals the clause text when clicked. */
export function ClauseRefs({ ids, clauses }: { ids: string[]; clauses: Clause[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const base = useId();
  if (!ids.length) return <span className="muted small">No clause cited</span>;
  const shown = open ? clauses.find((c) => c.id === open) : undefined;
  return (
    <div className="clause-refs">
      <span className="small muted">Cites </span>
      {ids.map((id) => {
        const known = clauses.some((c) => c.id === id);
        return (
          <button
            key={id}
            type="button"
            className={`clause-chip${known ? "" : " clause-chip-unknown"}`}
            aria-expanded={open === id}
            aria-controls={`${base}-clause`}
            onClick={() => setOpen(open === id ? null : id)}
          >
            {id}
          </button>
        );
      })}
      {open && (
        <div id={`${base}-clause`} className="clause-pop">
          {shown ? (
            <>
              <p className="clause-title">
                {shown.section} {shown.title}
              </p>
              <p>{shown.body}</p>
            </>
          ) : (
            <p className="text-danger">Clause {open} is not among the retrieved clauses. Check it before approving.</p>
          )}
        </div>
      )}
    </div>
  );
}

export function ClausesPanel({ clauses, cited }: { clauses: Clause[]; cited: string[] }) {
  if (!clauses.length) return <p className="muted small">No clauses retrieved yet.</p>;
  return (
    <ul className="clause-list">
      {clauses.map((c) => (
        <li key={c.id}>
          <details>
            <summary>
              <span className="mono">{c.id}</span>
              <span className="clause-list-title">{c.title}</span>
              {cited.includes(c.id) && <span className="pill pill-neutral">cited</span>}
            </summary>
            <p className="small">
              <span className="muted">Section {c.section}. </span>
              {c.body}
            </p>
          </details>
        </li>
      ))}
    </ul>
  );
}
