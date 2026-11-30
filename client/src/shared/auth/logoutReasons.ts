/** Plain-language reason shown once on the login page after a session ended. `signed_out` says nothing. */
const MESSAGES: Record<string, string> = {
  SESSION_IDLE: "You were signed out because you were inactive for a while.",
  SESSION_EXPIRED: "Your session has ended. Please sign in again.",
  REFRESH_INVALID: "Your session has ended. Please sign in again.",
  TOKEN_REUSED: "You were signed out for security reasons. Please sign in again.",
  SESSION_REVOKED: "Your access was changed. Please sign in again.",
  NOT_AUTHENTICATED: "Please sign in to continue.",
};

export function logoutMessage(reason: string | null | undefined): string | null {
  if (!reason || reason === "signed_out") return null;
  return MESSAGES[reason] ?? "Please sign in again.";
}
