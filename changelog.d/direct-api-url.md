## SPA reaches the API directly
### Changed
- The Vite dev proxy for `/api` is gone. The SPA calls the backend at `VITE_API_URL` from `client/.env` (see `client/.env.example`); left empty, requests stay on the page's own origin, as production behind nginx expects.
- Server-returned API paths that the browser loads itself (company logos, the interview `.ics` link) are prefixed with the API origin (`apiUrl` in `client/src/api/apiBase.ts`).
- Dev defaults: `PUBLIC_URL=http://127.0.0.1:5173` and `CORS_ALLOWED_ORIGINS` lists the SPA origins. Open the SPA on the same host as `VITE_API_URL`: the refresh cookie is SameSite=Strict.
