import axios from "axios";
import { toast } from "sonner";

// Minimal working versions (CONTRACTS section 9.2). U02 adds applyFieldErrors and
// useIdempotentMutation.

export interface ApiError {
  status: number;
  code: string;
  title: string;
  detail: string;
  fieldErrors: Record<string, string[]>;
  traceId?: string;
}

interface ProblemBody {
  code?: unknown;
  title?: unknown;
  detail?: unknown;
  fieldErrors?: unknown;
  traceId?: unknown;
}

const str = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);

export function normalizeError(e: unknown): ApiError {
  if (axios.isAxiosError(e)) {
    if (!e.response) {
      return {
        status: 0,
        code: "NETWORK_ERROR",
        title: "Cannot reach the server",
        detail: "Check your connection and try again.",
        fieldErrors: {},
      };
    }
    const body = (e.response.data ?? {}) as ProblemBody;
    const fieldErrors: Record<string, string[]> = {};
    if (body.fieldErrors && typeof body.fieldErrors === "object") {
      for (const [k, v] of Object.entries(body.fieldErrors)) {
        if (Array.isArray(v)) fieldErrors[k] = v.map((m) => String(m));
      }
    }
    const traceId = str(body.traceId) || str(e.response.headers?.["x-request-id"]);
    return {
      status: e.response.status,
      code: str(body.code, "UNKNOWN_ERROR"),
      title: str(body.title, "Something went wrong"),
      detail: str(body.detail),
      fieldErrors,
      ...(traceId ? { traceId } : {}),
    };
  }
  return {
    status: 0,
    code: "UNKNOWN_ERROR",
    title: "Something went wrong",
    detail: e instanceof Error ? e.message : "",
    fieldErrors: {},
  };
}

export function toastApiError(e: unknown, fallback = "Something went wrong"): void {
  const err = normalizeError(e);
  const message = err.detail || err.title || fallback;
  const suffix = err.traceId ? ` · ${err.traceId.slice(0, 8)}` : "";
  toast.error(`${message}${suffix}`);
}
