import axios from "axios";
import {
  useMutation,
  type UseMutationOptions,
  type UseMutationResult,
} from "@tanstack/react-query";
import { useRef } from "react";
import type { FieldValues, Path, UseFormSetError } from "react-hook-form";
import { toast } from "sonner";

/** The one error shape the app handles: problem+json flattened (CONTRACTS 3 and 9.2). */
export interface ApiError {
  status: number;
  code: string;
  title: string;
  detail: string;
  fieldErrors: Record<string, string[]>;
  traceId?: string;
}

/** What the response interceptor rejects with, so stacks survive and `instanceof` works. */
export class ApiRequestError extends Error implements ApiError {
  status: number;
  code: string;
  title: string;
  detail: string;
  fieldErrors: Record<string, string[]>;
  traceId?: string;
  constructor(error: ApiError) {
    super(error.detail || error.title);
    this.name = "ApiRequestError";
    this.status = error.status;
    this.code = error.code;
    this.title = error.title;
    this.detail = error.detail;
    this.fieldErrors = error.fieldErrors;
    if (error.traceId) this.traceId = error.traceId;
  }
}

interface ProblemBody {
  code?: unknown;
  title?: unknown;
  detail?: unknown;
  fieldErrors?: unknown;
  traceId?: unknown;
}

const str = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);

function titleForStatus(status: number): string {
  if (status === 502 || status === 503 || status === 504) return "The server is not available";
  if (status >= 500) return "Something went wrong on the server";
  if (status === 404) return "Not found";
  if (status === 403) return "You do not have permission to do that";
  if (status === 401) return "You need to sign in again";
  return "Something went wrong";
}

export function isApiError(e: unknown): e is ApiError {
  if (e instanceof ApiRequestError) return true;
  if (typeof e !== "object" || e === null || axios.isAxiosError(e)) return false;
  const o = e as Record<string, unknown>;
  return (
    typeof o.status === "number" &&
    typeof o.code === "string" &&
    typeof o.fieldErrors === "object" &&
    o.fieldErrors !== null
  );
}

function parseFieldErrors(raw: unknown): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    for (const [k, v] of Object.entries(raw)) {
      if (Array.isArray(v)) out[k] = v.map((m) => String(m));
      else if (typeof v === "string") out[k] = [v];
    }
  }
  return out;
}

function blobText(blob: Blob): Promise<string> {
  if (typeof blob.text === "function") return blob.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

/**
 * Requests made with `responseType: "blob"` (exports, document downloads) receive an error body as a
 * Blob too. Read it, and if it is problem+json put the parsed object back on the response so that
 * `normalizeError` sees code, detail and traceId. The response interceptor calls this first.
 */
export async function decodeBlobErrorBody(e: unknown): Promise<void> {
  if (!axios.isAxiosError(e) || !e.response || typeof Blob === "undefined") return;
  if (!(e.response.data instanceof Blob)) return;
  try {
    const parsed: unknown = JSON.parse(await blobText(e.response.data));
    e.response.data = parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    e.response.data = {}; // not JSON (an HTML error page): status alone tells the story
  }
}

/** Turn anything thrown by the API layer (problem+json, network failure, HTML error page) into ApiError. */
export function normalizeError(e: unknown): ApiError {
  if (isApiError(e)) return e;
  if (axios.isAxiosError(e)) {
    if (axios.isCancel(e)) {
      return {
        status: 0,
        code: "CANCELED",
        title: "Request cancelled",
        detail: "",
        fieldErrors: {},
      };
    }
    if (!e.response) {
      const timedOut = e.code === "ECONNABORTED" || e.code === "ETIMEDOUT";
      return {
        status: 0,
        code: timedOut ? "TIMEOUT" : "NETWORK_ERROR",
        title: timedOut ? "The server took too long to answer" : "Cannot reach the server",
        detail: "Check your connection and try again.",
        fieldErrors: {},
      };
    }
    const { status, data, headers } = e.response;
    // A non-JSON body (an nginx 502 page, say) is a string: never read fields off it.
    const body: ProblemBody = data && typeof data === "object" ? (data as ProblemBody) : {};
    const traceHeader = headers?.["x-request-id"];
    const traceId = str(body.traceId) || (typeof traceHeader === "string" ? traceHeader : "");
    return {
      status,
      code: str(body.code, `HTTP_${status}`),
      title: str(body.title, titleForStatus(status)),
      detail: str(body.detail),
      fieldErrors: parseFieldErrors(body.fieldErrors),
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

/** Standard catch handler: headline, first field errors, and the short trace id support quotes. */
export function toastApiError(e: unknown, fallback = "Something went wrong"): void {
  const err = normalizeError(e);
  if (err.code === "CANCELED") return;
  const message = err.detail || err.title || fallback;
  const suffix = err.traceId ? ` · ${err.traceId.slice(0, 8)}` : "";
  const fields = Object.values(err.fieldErrors).flat();
  const description =
    fields.length > 0 && err.detail === "" ? fields.slice(0, 3).join(" ") : undefined;
  toast.error(`${message}${suffix}`, description ? { description } : undefined);
}

/**
 * Put server `fieldErrors` (camelCase keys, dotted paths for nested fields) on the matching
 * react-hook-form fields. Returns true when at least one was applied, so callers can skip the toast.
 */
export function applyFieldErrors<T extends FieldValues>(
  e: unknown,
  setError: UseFormSetError<T>,
): boolean {
  const entries = Object.entries(normalizeError(e).fieldErrors).filter(
    ([, msgs]) => msgs.length > 0,
  );
  entries.forEach(([field, msgs], index) => {
    setError(
      field as Path<T>,
      { type: "server", message: msgs.join(" ") },
      { shouldFocus: index === 0 },
    );
  });
  return entries.length > 0;
}

export interface IdempotentContext {
  /** Pass to the request: `api.post(url, body, { idempotencyKey: ctx.idempotencyKey })`. */
  idempotencyKey: string;
}

export type IdempotentMutationOptions<TData, TVars, TContext = unknown> = Omit<
  UseMutationOptions<TData, ApiError, TVars, TContext>,
  "mutationFn" | "retry"
> & {
  mutationFn: (variables: TVars, context: IdempotentContext) => Promise<TData>;
};

const identities = new WeakMap<object, number>();
let nextIdentity = 1;

/**
 * Same variables -> same fingerprint. Files and forms are compared by identity (JSON cannot see them).
 * Plain values are reduced to a SHA-256 digest, so a password in the variables is never kept in a ref;
 * with no WebCrypto the fingerprint is unique, which only means the key is not reused on a retry.
 */
async function fingerprintOf(vars: unknown): Promise<string> {
  if (vars !== null && typeof vars === "object") {
    if (typeof FormData !== "undefined" && vars instanceof FormData)
      return `obj:${identityOf(vars)}`;
    if (typeof Blob !== "undefined" && vars instanceof Blob) return `obj:${identityOf(vars)}`;
  }
  try {
    const json = JSON.stringify(vars) ?? "undefined";
    const subtle = globalThis.crypto?.subtle;
    if (!subtle) return `uniq:${nextIdentity++}`;
    const digest = await subtle.digest("SHA-256", new TextEncoder().encode(json));
    return `sha:${Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("")}`;
  } catch {
    return `uniq:${nextIdentity++}`;
  }
}

function identityOf(o: object): number {
  let id = identities.get(o);
  if (id === undefined) {
    id = nextIdentity++;
    identities.set(o, id);
  }
  return id;
}

/**
 * A key may be reused only when the first try's outcome is unknown or transient: the request may
 * have reached the server (network error, timeout, 5xx, still in progress). After any other
 * rejection the server has stored that answer for the key, so a new attempt needs a new key.
 */
function keepKeyAfter(err: ApiError): boolean {
  return err.status === 0 || err.status >= 500 || err.code === "IDEMPOTENCY_IN_PROGRESS";
}

/**
 * useMutation for writes: never auto-retries (retry 0) and sends one Idempotency-Key per user intent.
 * If the user presses Save again with the same values after an unknown outcome, the same key is sent,
 * so the server replays instead of creating a second record (CONTRACTS 4.9, 9.2).
 */
export function useIdempotentMutation<TVars, TData, TContext = unknown>(
  opts: IdempotentMutationOptions<TData, TVars, TContext>,
): UseMutationResult<TData, ApiError, TVars, TContext> {
  const attempt = useRef<{ key: string; fingerprint: string } | null>(null);
  const { mutationFn, ...rest } = opts;
  return useMutation<TData, ApiError, TVars, TContext>({
    ...rest,
    retry: 0,
    mutationFn: async (variables) => {
      const fingerprint = await fingerprintOf(variables);
      const previous = attempt.current;
      const key =
        previous && previous.fingerprint === fingerprint ? previous.key : crypto.randomUUID();
      attempt.current = { key, fingerprint };
      try {
        const data = await mutationFn(variables, { idempotencyKey: key });
        attempt.current = null;
        return data;
      } catch (e) {
        const err = normalizeError(e);
        if (!keepKeyAfter(err)) attempt.current = null;
        throw err;
      }
    },
  });
}
