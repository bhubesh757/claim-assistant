# Claim Assistant web

Vite + React + TypeScript single-page app for adjusters. Static build, hash routing (GitHub Pages friendly).

```
npm install
npm run dev:mock   # in-browser fake API, login adjuster@demo.local / demo
npm run dev        # against VITE_API_URL (default http://localhost:8700)
npm run build      # tsc type-check + vite build -> dist/ (base /claim-assistant/)
```

Env vars (see `.env.example`; all are public, baked into the bundle):

- `VITE_API_URL` API base URL, default `http://localhost:8700`.
- `VITE_BASE` public path, default `/` in dev and `/claim-assistant/` in build.
- `VITE_MOCK=1` use the fake API in `src/api/mock.ts` (dev only; excluded from normal builds).

Mock mode outcomes: a new claim goes RECEIVED -> PROCESSING -> DRAFT in about 5 s. A description containing
"review", "blank" or "fail" ends in NEEDS_REVIEW, NEEDS_PHOTO or FAILED instead.

Layout: `src/api/` (types, HTTP client, mock, switch in `index.ts`), `src/pages/`, `src/components/`, `src/styles.css`.
