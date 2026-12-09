// Cross-tab guard for the silent refresh (BUG-U33-04). The refresh cookie is shared by every tab of
// the browser, so two tabs refreshing at the same moment present the same cookie. The server
// tolerates one such duplicate for a few seconds; this lock makes the tabs go one after another, so
// the second tab sends the cookie the first one just received (an ordinary rotation).
//
// 1. navigator.locks ("hrms-refresh") when the browser has it (exclusive, released if the tab dies).
// 2. Otherwise a short lease in localStorage. Both give up waiting after LOCK_WAIT_MS and carry on
//    without the lock: a stuck lock must never keep anyone from signing in.

export const REFRESH_LOCK_NAME = "hrms-refresh";
export const LEASE_KEY = "hrms-refresh-lease";
/** Changes after every successful refresh in any tab. Holds a random id and a time, never a token. */
export const EPOCH_KEY = "hrms-refresh-epoch";
export const LOCK_WAIT_MS = 10_000;
export const LEASE_TTL_MS = 15_000;
const LEASE_POLL_MS = 50;

type Lease = { owner: string; expires: number };

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

function readLease(): Lease | null {
  try {
    const raw = window.localStorage.getItem(LEASE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Lease>;
    if (typeof parsed.owner === "string" && typeof parsed.expires === "number") {
      return { owner: parsed.owner, expires: parsed.expires };
    }
  } catch {
    /* unreadable or blocked storage: treat as no lease */
  }
  return null;
}

async function withLease<T>(task: () => Promise<T>): Promise<T> {
  const owner = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  const deadline = Date.now() + LOCK_WAIT_MS;
  let held = false;
  try {
    while (Date.now() < deadline) {
      const current = readLease();
      if (current === null || current.expires <= Date.now()) {
        window.localStorage.setItem(
          LEASE_KEY,
          JSON.stringify({ owner, expires: Date.now() + LEASE_TTL_MS } satisfies Lease),
        );
        await sleep(LEASE_POLL_MS); // let a simultaneous writer overwrite us, then check who won
        if (readLease()?.owner === owner) {
          held = true;
          break;
        }
      } else {
        await sleep(LEASE_POLL_MS);
      }
    }
  } catch {
    /* storage blocked: carry on without the lease */
  }
  try {
    return await task();
  } finally {
    if (held && readLease()?.owner === owner) {
      try {
        window.localStorage.removeItem(LEASE_KEY);
      } catch {
        /* ignore */
      }
    }
  }
}

export function readRefreshEpoch(): string | null {
  try {
    return window.localStorage.getItem(EPOCH_KEY);
  } catch {
    return null;
  }
}

/** Tell the other tabs that a refresh just completed (they may skip theirs, see `refreshSession`). */
export function bumpRefreshEpoch(): void {
  try {
    window.localStorage.setItem(
      EPOCH_KEY,
      `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`,
    );
  } catch {
    /* storage blocked: other tabs simply refresh too */
  }
}

/** Run `task` while holding the cross-tab refresh lock (best effort: it never blocks for long). */
export async function withRefreshLock<T>(task: () => Promise<T>): Promise<T> {
  const locks: LockManager | undefined =
    typeof navigator === "undefined" ? undefined : navigator.locks;
  if (locks && typeof locks.request === "function") {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), LOCK_WAIT_MS);
    let granted = false;
    try {
      return await locks.request(REFRESH_LOCK_NAME, { signal: controller.signal }, async () => {
        granted = true;
        clearTimeout(timer);
        return task();
      });
    } catch (e) {
      // Only the wait timing out is swallowed; an error from the task itself is the caller's.
      if (granted || !(e instanceof DOMException && e.name === "AbortError")) throw e;
      return task();
    } finally {
      clearTimeout(timer);
    }
  }
  return withLease(task);
}
