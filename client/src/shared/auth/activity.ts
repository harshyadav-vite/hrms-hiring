import { broadcastActivity, onAuthMessage, type AuthMessage } from "./crossTab";
import { useAuthStore } from "./authStore";

/** Time of the last user activity in any tab of this browser (ms since epoch). */
let lastActivityAt = Date.now();

export function getLastActivity(): number {
  return lastActivityAt;
}

/** Record activity. Never moves backwards (a late message from another tab cannot shorten the session). */
export function touchActivity(at: number = Date.now()): void {
  if (at > lastActivityAt) lastActivityAt = at;
}

/** Another tab's message: a logout there signs this tab out; activity there counts here too. */
export function handleAuthMessage(message: AuthMessage): void {
  if (message.type === "logout") {
    useAuthStore.getState().forceLogout(message.reason, { fromOtherTab: true });
  } else {
    touchActivity(message.at);
  }
}

/** Listen to other tabs for as long as the caller stays mounted. */
export function startCrossTabSync(): () => void {
  return onAuthMessage(handleAuthMessage);
}

const BROADCAST_EVERY_MS = 10_000;
let lastBroadcast = 0;

/** Local activity: remember it and tell the other tabs (at most every 10 s). */
export function recordLocalActivity(now: number = Date.now()): void {
  touchActivity(now);
  if (now - lastBroadcast >= BROADCAST_EVERY_MS) {
    lastBroadcast = now;
    broadcastActivity(now);
  }
}

/** Test helper. */
export function resetActivityForTests(now: number = Date.now()): void {
  lastActivityAt = now;
  lastBroadcast = 0;
}
