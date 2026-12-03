import { useAuthStore } from "@/shared/auth";

// Application ids that the server has said are already blacklisted (AS-188). `ApplicantAction.eligible`
// is synchronous, so the drawer button reads this set; the add dialog fills it from its server check
// and after a successful add, and a removal clears it so the button never stays off by mistake.
//
// Keys are user + company + application, so a flag never carries over to another signed-in user or
// another company in the same tab (the cache lives as long as the page, not the session).
const blocked = new Set<string>();

function userId(): string {
  return useAuthStore.getState().me?.user.id ?? "";
}

/** The company of the screen being shown (company routes are always /c/<slug>/...). */
function routeCompany(): string {
  return /^\/c\/([^/]+)/.exec(window.location.pathname)?.[1] ?? "";
}

const keyOf = (company: string, applicationId: string) => `${userId()}|${company}|${applicationId}`;

/** Reads for the company of the current route (the registry's `eligible` has no company). */
export function isKnownBlocked(applicationId: string, company = routeCompany()): boolean {
  return userId() !== "" && blocked.has(keyOf(company, applicationId));
}

export function setKnownBlocked(company: string, applicationId: string, value: boolean): void {
  if (userId() === "") return;
  if (value) blocked.add(keyOf(company, applicationId));
  else blocked.delete(keyOf(company, applicationId));
}

export function clearKnownBlocked(): void {
  blocked.clear();
}

// Signing out (or in as someone else) drops everything.
useAuthStore.subscribe((state, previous) => {
  if ((state.me?.user.id ?? "") !== (previous.me?.user.id ?? "")) blocked.clear();
});
