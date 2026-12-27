import { useEffect, useState } from "react";
import { api } from "../api";
import type { Finding, Photo } from "../api/types";
import { errorMessage, humanize } from "../format";

interface Props {
  claimId: string;
  photos: Photo[];
  findings: Finding[];
  active: string | null;
  setActive: (id: string | null) => void;
}

/** Global 1-based number for each finding, used on boxes, lists and draft items. */
export function findingNumbers(findings: Finding[]): Map<string, number> {
  return new Map(findings.map((f, i) => [f.id, i + 1]));
}

export function Photos({ claimId, photos, findings, active, setActive }: Props) {
  const nums = findingNumbers(findings);
  if (!photos.length) return <p className="muted">No photos on this claim.</p>;
  return (
    <ul className="photo-grid">
      {photos.map((p, i) => (
        <li key={p.id}>
          <PhotoWithBoxes
            claimId={claimId}
            photo={p}
            index={i + 1}
            findings={findings.filter((f) => f.photo_id === p.id)}
            nums={nums}
            active={active}
            setActive={setActive}
          />
        </li>
      ))}
    </ul>
  );
}

function PhotoWithBoxes({
  claimId,
  photo,
  index,
  findings,
  nums,
  active,
  setActive,
}: {
  claimId: string;
  photo: Photo;
  index: number;
  findings: Finding[];
  nums: Map<string, number>;
  active: string | null;
  setActive: (id: string | null) => void;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  // Photos need the bearer token, so fetch them as blobs instead of <img src=url>.
  useEffect(() => {
    let url: string | null = null;
    let cancelled = false;
    setError(null);
    api
      .photoBlob(claimId, photo)
      .then((b) => {
        if (cancelled) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch((e) => !cancelled && setError(errorMessage(e)));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
    // photo.url is stable per photo id
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [claimId, photo.id, attempt]);

  const ratio = photo.width && photo.height ? `${photo.width} / ${photo.height}` : "4 / 3";
  const label = `Photo ${index}${findings.length ? `, ${findings.length} finding${findings.length > 1 ? "s" : ""}` : ", no findings"}`;

  return (
    <figure className="photo">
      <div className="photo-frame" style={{ aspectRatio: ratio }}>
        {src ? (
          <img src={src} alt={label} />
        ) : error ? (
          <div className="photo-placeholder">
            <span>Photo could not be loaded: {error}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAttempt((a) => a + 1)}>
              Try again
            </button>
          </div>
        ) : (
          <div className="photo-placeholder" role="status">
            <span className="spinner" aria-hidden="true" /> Loading photo
          </div>
        )}
        {src &&
          findings.map((f) => (
            <div
              key={f.id}
              className={`bbox sev-${f.severity}${active === f.id ? " bbox-active" : ""}`}
              style={{
                left: `${f.bbox.x * 100}%`,
                top: `${f.bbox.y * 100}%`,
                width: `${f.bbox.w * 100}%`,
                height: `${f.bbox.h * 100}%`,
              }}
              onMouseEnter={() => setActive(f.id)}
              onMouseLeave={() => setActive(null)}
              aria-hidden="true"
            >
              <span className="bbox-tag">
                {nums.get(f.id)} {humanize(f.damage_class)}
              </span>
            </div>
          ))}
      </div>
      <figcaption className="muted small">
        {label}
        {photo.width ? ` · ${photo.width}×${photo.height}` : ""}
      </figcaption>
    </figure>
  );
}

export function FindingsList({
  findings,
  active,
  setActive,
}: {
  findings: Finding[];
  active: string | null;
  setActive: (id: string | null) => void;
}) {
  const nums = findingNumbers(findings);
  const versions = [...new Set(findings.map((f) => f.model_version))];
  const stub = versions.some((v) => v.toLowerCase().startsWith("stub"));
  return (
    <>
      {stub && (
        <div className="alert alert-info" role="note">
          <div>
            <strong>Stub vision model ({versions.join(", ")})</strong>
            <p>These detections are placeholders generated from the image bytes, not output from a trained model. Check every photo yourself.</p>
          </div>
        </div>
      )}
      <table className="table table-compact">
        <caption className="sr-only">Damage findings</caption>
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Damage</th>
            <th scope="col">Severity</th>
            <th scope="col" className="num">Score</th>
            <th scope="col">Model</th>
          </tr>
        </thead>
        <tbody>
          {findings.map((f) => (
            <tr
              key={f.id}
              className={active === f.id ? "row-active" : undefined}
              onMouseEnter={() => setActive(f.id)}
              onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(f.id)}
              onBlur={() => setActive(null)}
              tabIndex={0}
            >
              <td>{nums.get(f.id)}</td>
              <td>{humanize(f.damage_class)}</td>
              <td>
                <span className={`sev sev-${f.severity}`}>{f.severity}</span>
              </td>
              <td className={`num${f.score < 0.5 ? " low-score" : ""}`}>
                {f.score.toFixed(2)}
                {f.score < 0.5 && <span className="small"> low</span>}
              </td>
              <td className="mono small">{f.model_version}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
