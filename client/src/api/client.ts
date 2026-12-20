import axios, { type AxiosInstance, type InternalAxiosRequestConfig } from "axios";
import { useAuthStore } from "@/shared/auth/authStore";
import { bumpRefreshEpoch, readRefreshEpoch, withRefreshLock } from "./refreshLock";
import { API_BASE } from "./apiBase";
import { ApiRequestError, decodeBlobErrorBody, normalizeError } from "./errors";

// The ONLY axios instance in the app (ESLint forbids importing axios elsewhere). CONTRACTS 9.2.

declare module "axios" {
  interface AxiosRequestConfig {
    /** One key per user intent; reused on a manual retry (useIdempotentMutation does this). */
    idempotencyKey?: string;
    /** Do not attach the bearer token and do not try a silent refresh on 401 (the refresh call itself). */
    skipAuthRefresh?: boolean;
    /** A 401 here is an answer, not a reason to sign the user out (bootstrap, login). */
    silentAuthFailure?: boolean;
    /** Internal: this request was already replayed once after a refresh. */
    _retried?: boolean;
  }
}

export const api: AxiosInstance = axios.create({
  baseURL: API_BASE,
  withCredentials: true,
  timeout: 60_000,
});

/** cpath("vdtc", "/jobs") -> "/c/vdtc/jobs" */
export function cpath(company: string, path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `/c/${company}${clean}`;
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}

const WRITE_METHODS = new Set(["post", "put", "patch", "delete"]);

/** Request interceptor part 1: the Idempotency-Key header on every write. */
export function addIdempotencyKey(config: InternalAxiosRequestConfig): InternalAxiosRequestConfig {
  const method = (config.method ?? "get").toLowerCase();
  if (WRITE_METHODS.has(method)) {
    // Stored on the config so a replay after a token refresh sends the very same key.
    config.idempotencyKey ??= newIdempotencyKey();
    config.headers.set("Idempotency-Key", config.idempotencyKey);
  }
  return config;
}

/** Request interceptor part 2: bearer token from the auth store. */
function addBearer(config: InternalAxiosRequestConfig): InternalAxiosRequestConfig {
  if (config.skipAuthRefresh) return config;
  const token = useAuthStore.getState().accessToken;
  if (token) config.headers.set("Authorization", `Bearer ${token}`);
  else config.headers.delete("Authorization");
  return config;
}

api.interceptors.request.use(addIdempotencyKey);
api.interceptors.request.use(addBearer);

interface TokenPair {
  accessToken: string;
  accessExpiresAt: string;
  mustChangePassword?: boolean;
}

let refreshing: Promise<void> | null = null;

/** This tab still holds an access token with comfortable life left (so it needs nothing new). */
function hasLiveToken(): boolean {
  const { accessToken, accessExpiresAt } = useAuthStore.getState();
  return !!accessToken && !!accessExpiresAt && Date.parse(accessExpiresAt) - Date.now() > 30_000;
}

/**
 * Silent refresh. Single flight: every caller during a refresh shares one request, so five
 * concurrent 401s (or StrictMode's double boot effect) cost one rotation. Across tabs the request
 * runs under a lock (`withRefreshLock`), so two tabs never present the same cookie together
 * (a second rotation with the old cookie would look like token theft; BUG-U33-04).
 *
 * `tokenRejected`: the caller got a 401 for the current token, so a new token is needed whatever
 * other tabs did. Without it, a tab that held the lock-wait while another tab refreshed, and still
 * has a live token, skips its own rotation (the access token lives only in this tab's memory, so
 * a tab with no usable token always refreshes).
 */
export function refreshSession(
  options: { silent?: boolean; tokenRejected?: boolean } = {},
): Promise<void> {
  const epochBefore = readRefreshEpoch();
  refreshing ??= withRefreshLock(async () => {
    if (!options.tokenRejected && readRefreshEpoch() !== epochBefore && hasLiveToken()) {
      return null; // another tab refreshed while we waited and this tab needs nothing new
    }
    const res = await api.post<TokenPair>(
      "/auth/refresh",
      {},
      {
        skipAuthRefresh: true,
        silentAuthFailure: options.silent ?? false,
      },
    );
    bumpRefreshEpoch();
    return res;
  })
    .then((res) => {
      if (res) useAuthStore.getState().setToken(res.data.accessToken, res.data.accessExpiresAt);
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

/** Test helper: forget an in-flight refresh (a test may leave one hanging on purpose). */
export function resetRefreshForTests(): void {
  refreshing = null;
}

/** Codes that mean the session is over: sign out and say why. */
const SESSION_ENDED = new Set([
  "TOKEN_REUSED",
  "SESSION_EXPIRED",
  "SESSION_IDLE",
  "SESSION_REVOKED",
  "REFRESH_INVALID",
  "NOT_AUTHENTICATED",
]);
/** Codes a fresh access token can fix. */
const TOKEN_REFRESHABLE = new Set(["TOKEN_EXPIRED", "TOKEN_INVALID"]);

async function onResponseError(e: unknown): Promise<never> {
  await decodeBlobErrorBody(e);
  const error = normalizeError(e);

  if (error.status === 401 && axios.isAxiosError(e) && e.config) {
    const config = e.config;
    if (TOKEN_REFRESHABLE.has(error.code) && !config.skipAuthRefresh && !config._retried) {
      // If the refresh fails it rejects with its own ApiError (and has already ended the session).
      await refreshSession({ tokenRejected: true });
      config._retried = true;
      return api.request(config);
    }
    if (SESSION_ENDED.has(error.code) && !config.silentAuthFailure) {
      useAuthStore.getState().forceLogout(error.code);
    }
  }
  throw new ApiRequestError(error);
}

api.interceptors.response.use((response) => response, onResponseError);
