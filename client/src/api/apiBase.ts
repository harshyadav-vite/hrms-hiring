// Where the SPA reaches the API. VITE_API_URL (client/.env) is the backend's origin, for example
// http://127.0.0.1:8000. Left empty, requests go to the page's own origin (production: nginx proxies
// /api to Django). There is no Vite dev proxy: in development the browser calls the backend directly.
//
// The refresh cookie is SameSite=Strict, so the backend must be on the same host the browser shows
// for the SPA (127.0.0.1 vs localhost are different sites). The backend's PUBLIC_URL /
// CORS_ALLOWED_ORIGINS must list the SPA's origin.

export const API_ORIGIN: string = (import.meta.env.VITE_API_URL ?? "").trim().replace(/\/+$/, "");

export const API_BASE = `${API_ORIGIN}/api/v1`;

/**
 * Prefix an API path the server returned (for example a company `logoUrl` of
 * `/api/v1/public/companies/x/logo`) with the API origin, so <img>/<a> load it from the backend.
 * Absolute URLs, blob: URLs and non-API paths are returned unchanged.
 */
export function apiUrl(path: string, origin?: string): string;
export function apiUrl(path: string | null | undefined, origin?: string): string | undefined;
export function apiUrl(path: string | null | undefined, origin: string = API_ORIGIN) {
  if (!path) return undefined;
  return path.startsWith("/api/") ? `${origin}${path}` : path;
}
