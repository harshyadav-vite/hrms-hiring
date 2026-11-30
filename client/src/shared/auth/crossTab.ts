/**
 * Cross-tab messages on BroadcastChannel("hrms-auth"): a logout in one tab signs out every tab, and
 * activity in one tab keeps all tabs from idling out (frontend guide, Auth & session).
 * Payloads carry no personal data: a reason code and a timestamp.
 */
export const AUTH_CHANNEL = "hrms-auth";

export type AuthMessage = { type: "logout"; reason?: string } | { type: "activity"; at: number };

let channel: BroadcastChannel | null | undefined;

function getChannel(): BroadcastChannel | null {
  if (channel !== undefined) return channel;
  try {
    channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(AUTH_CHANNEL);
  } catch {
    channel = null;
  }
  return channel;
}

function post(message: AuthMessage): void {
  try {
    getChannel()?.postMessage(message);
  } catch {
    /* a closed channel must never break the app */
  }
}

export function broadcastLogout(reason?: string): void {
  post(reason === undefined ? { type: "logout" } : { type: "logout", reason });
}

export function broadcastActivity(at: number): void {
  post({ type: "activity", at });
}

function isAuthMessage(data: unknown): data is AuthMessage {
  if (typeof data !== "object" || data === null) return false;
  const m = data as { type?: unknown; at?: unknown };
  return m.type === "logout" || (m.type === "activity" && typeof m.at === "number");
}

/** Listen for messages from other tabs. Returns the unsubscribe function. */
export function onAuthMessage(handler: (message: AuthMessage) => void): () => void {
  const ch = getChannel();
  if (!ch) return () => undefined;
  const listener = (event: MessageEvent<unknown>) => {
    if (isAuthMessage(event.data)) handler(event.data);
  };
  ch.addEventListener("message", listener);
  return () => ch.removeEventListener("message", listener);
}
