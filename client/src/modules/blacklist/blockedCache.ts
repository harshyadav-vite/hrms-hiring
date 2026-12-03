// Application ids that the server has said are already blacklisted (AS-188). `ApplicantAction.eligible`
// is synchronous, so the drawer button reads this set; the add dialog fills it from its server check
// and after a successful add, and a removal clears it so the button never stays off by mistake.
const blocked = new Set<string>();

export function isKnownBlocked(applicationId: string): boolean {
  return blocked.has(applicationId);
}

export function setKnownBlocked(applicationId: string, value: boolean): void {
  if (value) blocked.add(applicationId);
  else blocked.delete(applicationId);
}

export function clearKnownBlocked(): void {
  blocked.clear();
}
