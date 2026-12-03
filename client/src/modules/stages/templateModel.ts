/**
 * Pure rules of the stage template editor (H01). A template is an ordered list of keys: `applied`,
 * `screening`, `shortlisted` (always in that order, Applied first) with the company's custom stages
 * (`custom:<id>`) placed anywhere after Applied. The server enforces the same rules.
 */

export const CORE_ENTRIES = ["applied", "screening", "shortlisted"] as const;
export const CORE_LABELS: Record<string, string> = {
  applied: "Applied",
  screening: "Screening",
  shortlisted: "Shortlisted",
};

export const isCustom = (key: string): boolean => key.startsWith("custom:");

/** Messages that stop the template from being saved; empty when it is valid. */
export function validateEntries(entries: string[]): string[] {
  const messages: string[] = [];
  if (entries[0] !== "applied") messages.push("Applied must stay first.");
  const core = entries.filter((e) => !isCustom(e));
  const inOrder =
    core.length === CORE_ENTRIES.length && core.every((e, i) => e === CORE_ENTRIES[i]);
  if (!inOrder) messages.push("Applied, Screening and Shortlisted must stay in this order.");
  return messages;
}

/** Move the entry at `from` to index `to` (clamped). Returns a new list. */
export function moveEntry(entries: string[], from: number, to: number): string[] {
  if (from < 0 || from >= entries.length) return entries;
  const target = Math.max(0, Math.min(entries.length - 1, to));
  if (target === from) return entries;
  const next = entries.slice();
  const [item] = next.splice(from, 1);
  if (item === undefined) return entries;
  next.splice(target, 0, item);
  return next;
}

export function removeEntry(entries: string[], key: string): string[] {
  return isCustom(key) ? entries.filter((e) => e !== key) : entries;
}

/** Add a custom stage at the end (the user then drags it into place). */
export function addEntry(entries: string[], key: string): string[] {
  return isCustom(key) && !entries.includes(key) ? [...entries, key] : entries;
}

/** The visible name of a key: core label, the stage's name, or a placeholder for a stage gone. */
export function entryLabel(key: string, names: Record<string, string>): string {
  return CORE_LABELS[key] ?? names[key] ?? "Unknown stage";
}

export function sameEntries(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((e, i) => e === b[i]);
}
