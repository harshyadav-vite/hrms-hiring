import { refreshSession } from "@/api/client";
import { fetchMe } from "@/api/hooks/me";
import { useAuthStore } from "./authStore";

/** If the server does not answer within this long, the app opens as signed out (frontend guide). */
export const BOOT_WATCHDOG_MS = 8000;

let booting: Promise<void> | null = null;

async function run(): Promise<void> {
  const store = useAuthStore;
  let abandoned = false;
  const watchdog = setTimeout(() => {
    if (store.getState().status === "booting") {
      abandoned = true;
      store.getState().setAnonymous();
    }
  }, BOOT_WATCHDOG_MS);
  try {
    await refreshSession({ silent: true });
    const me = await fetchMe();
    if (abandoned) {
      store.getState().setAnonymous(); // gave up already: drop the token a late refresh stored
      return;
    }
    const { accessToken, accessExpiresAt } = store.getState();
    if (!accessToken || !accessExpiresAt) throw new Error("token missing after refresh");
    store.getState().setSession({ accessToken, accessExpiresAt, me });
  } catch {
    // No cookie, expired session, or the server is down: start signed out. No toast, no reason.
    // (also drops any token a half-finished restore left behind)
    if (store.getState().status !== "authenticated") store.getState().setAnonymous();
  } finally {
    clearTimeout(watchdog);
  }
}

/**
 * Restore the session on page load: silent refresh (cookie) then GET /me. Called once; StrictMode's
 * double effect and several callers share one run, so the cookie is rotated only once.
 */
export function bootstrapSession(): Promise<void> {
  booting ??= run();
  return booting;
}

/** Test helper: allow bootstrapSession to run again. */
export function resetBootstrapForTests(): void {
  booting = null;
}

/** Re-read `/me` (permissions, companies, session limits) and store it if anything changed. */
export async function refreshMe(): Promise<void> {
  try {
    const me = await fetchMe();
    const current = useAuthStore.getState().me;
    if (
      useAuthStore.getState().status === "authenticated" &&
      JSON.stringify(current) !== JSON.stringify(me)
    ) {
      useAuthStore.getState().setMe(me);
    }
  } catch {
    /* a 401 is handled by the API client; anything else is retried on the next poll */
  }
}
