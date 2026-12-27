import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api } from "../api";
import { ACCEPTED_TYPES, MAX_PHOTOS, MAX_PHOTO_BYTES } from "../api/types";
import { ErrorBox, Loading } from "../components/Feedback";
import { errorMessage } from "../format";
import { href, navigate } from "../router";
import { useResource } from "../useAsync";

interface Picked {
  key: string;
  file: File;
  url: string;
}

const mb = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);

export function NewClaimPage() {
  const policies = useResource(() => api.policies(), []);
  const [policyNo, setPolicyNo] = useState("");
  const [description, setDescription] = useState("");
  const [photos, setPhotos] = useState<Picked[]>([]);
  const [rejected, setRejected] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const photosRef = useRef(photos);
  photosRef.current = photos;

  // Free preview URLs when leaving the page.
  useEffect(() => () => photosRef.current.forEach((p) => URL.revokeObjectURL(p.url)), []);

  function addFiles(list: FileList | File[]) {
    const problems: string[] = [];
    const next = [...photos];
    for (const f of Array.from(list)) {
      if (!ACCEPTED_TYPES.includes(f.type)) {
        problems.push(`${f.name}: not a JPEG, PNG or WebP image.`);
      } else if (f.size > MAX_PHOTO_BYTES) {
        problems.push(`${f.name}: ${mb(f.size)} is over the 8 MB limit.`);
      } else if (next.length >= MAX_PHOTOS) {
        problems.push(`${f.name}: a claim can have at most ${MAX_PHOTOS} photos.`);
      } else if (next.some((p) => p.file.name === f.name && p.file.size === f.size)) {
        problems.push(`${f.name}: already added.`);
      } else {
        next.push({ key: `${f.name}-${f.size}-${f.lastModified}-${Math.random()}`, file: f, url: URL.createObjectURL(f) });
      }
    }
    setPhotos(next);
    setRejected(problems);
  }

  function remove(key: string) {
    setPhotos((ps) => {
      const p = ps.find((x) => x.key === key);
      if (p) URL.revokeObjectURL(p.url);
      return ps.filter((x) => x.key !== key);
    });
    setRejected([]);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  }

  const policyMissing = !policyNo;
  const photosMissing = photos.length === 0;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (policyMissing || photosMissing) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.createClaim(policyNo, description, photos.map((p) => p.file));
      navigate(`/claims/${res.id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  const selected = policies.data?.find((p) => p.policy_no === policyNo);

  return (
    <>
      <div className="page-head">
        <div>
          <h1 tabIndex={-1}>New claim</h1>
          <p className="muted">Upload photos of the damage. The system detects damage, finds the policy clauses and drafts a note for you to review.</p>
        </div>
      </div>

      <form className="card form-card" onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="policy">Policy</label>
          {policies.loading ? (
            <Loading label="Loading policies" />
          ) : policies.error ? (
            <ErrorBox title="Could not load policies" message={policies.error} onRetry={() => policies.reload()} />
          ) : (
            <select
              id="policy"
              value={policyNo}
              onChange={(e) => setPolicyNo(e.target.value)}
              aria-invalid={touched && policyMissing}
              aria-describedby={touched && policyMissing ? "policy-err" : "policy-help"}
              required
            >
              <option value="">Choose a policy...</option>
              {policies.data?.map((p) => (
                <option key={p.policy_no} value={p.policy_no}>
                  {p.policy_no} · {p.policy_version} · {p.vehicle}
                </option>
              ))}
            </select>
          )}
          {touched && policyMissing ? (
            <p id="policy-err" className="field-error">Choose the policy this claim is for.</p>
          ) : (
            <p id="policy-help" className="hint">
              {selected ? `Holder: ${selected.holder_name}. Wording ${selected.policy_version}.` : "Policy number, wording version and vehicle."}
            </p>
          )}
        </div>

        <div className="field">
          <label htmlFor="desc">
            What happened <span className="optional">(optional)</span>
          </label>
          <textarea
            id="desc"
            rows={3}
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="e.g. Reversed into a post in a car park; rear bumper dented."
          />
        </div>

        <fieldset className="field">
          <legend>Photos</legend>
          <div
            className={`dropzone${dragging ? " dropzone-active" : ""}${touched && photosMissing ? " dropzone-invalid" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <p>
              <strong>Drag photos here</strong> or{" "}
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => input.current?.click()} disabled={photos.length >= MAX_PHOTOS}>
                Choose files
              </button>
            </p>
            <p className="hint" id="photos-help">
              JPEG, PNG or WebP. Up to {MAX_PHOTOS} photos, 8 MB each. {photos.length}/{MAX_PHOTOS} added.
            </p>
            <input
              ref={input}
              type="file"
              accept={ACCEPTED_TYPES.join(",")}
              multiple
              hidden
              aria-describedby="photos-help"
              onChange={(e) => {
                if (e.target.files) addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
          {touched && photosMissing && <p className="field-error">Add at least one photo.</p>}
          {rejected.length > 0 && (
            <ul className="field-error list-plain" role="alert">
              {rejected.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          )}
          {photos.length > 0 && (
            <ul className="previews">
              {photos.map((p) => (
                <li key={p.key} className="preview">
                  <img src={p.url} alt={`Preview of ${p.file.name}`} />
                  <div className="preview-meta">
                    <span className="preview-name" title={p.file.name}>
                      {p.file.name}
                    </span>
                    <span className="muted small">{mb(p.file.size)}</span>
                  </div>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => remove(p.key)} aria-label={`Remove ${p.file.name}`}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </fieldset>

        {error && <ErrorBox title="Claim not submitted" message={error} />}

        <div className="form-actions">
          <a className="btn btn-ghost" href={href("/")}>
            Cancel
          </a>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Uploading..." : "Submit claim"}
          </button>
        </div>
      </form>
    </>
  );
}
