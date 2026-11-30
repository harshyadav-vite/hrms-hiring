import axios, { type AxiosInstance, type InternalAxiosRequestConfig } from "axios";

// The ONLY axios instance in the app (ESLint forbids importing axios elsewhere). U02 completes the
// auth header, 401 refresh handling and error normalisation (CONTRACTS section 9.2).

declare module "axios" {
  interface AxiosRequestConfig {
    /** Reuse one key for a manual retry of the same user intent. */
    idempotencyKey?: string;
  }
}

export const api: AxiosInstance = axios.create({
  baseURL: "/api/v1",
  withCredentials: true,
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

export function addIdempotencyKey(config: InternalAxiosRequestConfig): InternalAxiosRequestConfig {
  const method = (config.method ?? "get").toLowerCase();
  if (WRITE_METHODS.has(method)) {
    config.headers.set("Idempotency-Key", config.idempotencyKey ?? newIdempotencyKey());
  }
  return config;
}

api.interceptors.request.use(addIdempotencyKey);
