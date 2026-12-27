import { useState, type FormEvent } from "react";
import { MOCK, api } from "../api";
import { setSession } from "../auth";
import { errorMessage } from "../format";
import { currentPath, navigate } from "../router";

export function LoginPage() {
  const [email, setEmail] = useState(MOCK ? "adjuster@demo.local" : "");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.login(email.trim(), password);
      setSession(res.access_token, res.user);
      const next = new URLSearchParams(currentPath().split("?")[1] ?? "").get("next");
      navigate(next && next.startsWith("/") && !next.startsWith("/login") ? next : "/", true);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <div className="card login-card">
        <h1 tabIndex={-1}>Sign in</h1>
        <p className="muted">Review damage findings and draft claim notes. Every draft needs a person to approve it.</p>
        <form onSubmit={submit} noValidate={false}>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
            {busy ? "Signing in..." : "Sign in"}
          </button>
          {MOCK && <p className="hint">Mock mode password: demo</p>}
        </form>
      </div>
    </div>
  );
}
