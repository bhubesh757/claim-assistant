import { useEffect, useState } from "react";
import { MOCK } from "./api";
import { clearSession, getToken, getUser, onSessionChange } from "./auth";
import { href, navigate, useHashPath } from "./router";
import { LoginPage } from "./pages/LoginPage";
import { ClaimsPage } from "./pages/ClaimsPage";
import { NewClaimPage } from "./pages/NewClaimPage";
import { ClaimPage } from "./pages/ClaimPage";
import { Empty } from "./components/Feedback";

function useSession() {
  const [token, setToken] = useState(getToken);
  useEffect(() => onSessionChange(() => setToken(getToken())), []);
  return token;
}

export function App() {
  const path = useHashPath();
  const token = useSession();
  const user = getUser();

  // Any 401 clears the session; send the user to login and remember where they were.
  useEffect(() => {
    if (!token && !path.startsWith("/login")) {
      const next = path === "/" ? "" : `?next=${encodeURIComponent(path)}`;
      navigate(`/login${next}`, true);
    }
  }, [token, path]);

  // Move focus to the main heading on route change, for keyboard and screen reader users.
  useEffect(() => {
    const h = document.querySelector<HTMLElement>("main h1");
    h?.focus({ preventScroll: false });
  }, [path]);

  let page;
  const claimMatch = path.match(/^\/claims\/([^/?]+)/);
  if (path.startsWith("/login")) page = <LoginPage />;
  else if (!token) page = null;
  else if (path === "/" || path.startsWith("/claims?") || path === "/claims") page = <ClaimsPage />;
  else if (path === "/new") page = <NewClaimPage />;
  else if (claimMatch) page = <ClaimPage key={claimMatch[1]} id={decodeURIComponent(claimMatch[1])} />;
  else
    page = (
      <Empty title="Page not found">
        <a href={href("/")}>Go to claims</a>
      </Empty>
    );

  const onLogin = path.startsWith("/login");

  return (
    <div className="shell">
      <a className="skip-link" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-inner">
          <a className="brand" href={href("/")}>
            <span className="brand-mark" aria-hidden="true" />
            Claim Assistant
          </a>
          {token && !onLogin && (
            <nav aria-label="Main" className="topnav">
              <a href={href("/")} aria-current={path === "/" ? "page" : undefined}>
                Claims
              </a>
              <a href={href("/new")} aria-current={path === "/new" ? "page" : undefined}>
                New claim
              </a>
              <span className="topnav-user" title={user?.role}>
                {user?.email}
              </span>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => clearSession()}>
                Sign out
              </button>
            </nav>
          )}
        </div>
        {MOCK && (
          <div className="mock-banner" role="note">
            Mock mode: data comes from a fake API in this browser tab and resets on reload.
          </div>
        )}
      </header>
      <main id="main" tabIndex={-1} className="main">
        {page}
      </main>
      <footer className="footer">Portfolio demo. Fictional policies; no real customer data.</footer>
    </div>
  );
}
