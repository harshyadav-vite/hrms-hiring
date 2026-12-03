import type { AnswerMap, FormSchema } from "@/form-engine";

// Browser autosave of an application in progress (G06): kept for one day and cleared on submit.
// Only answers to questions that carry no personal data (`pii: "none"`) are kept: not the name,
// phone, email or resume (they are quick to type again and are the data a shared computer must not
// leak), never file bytes, never compensation. The draft belongs to one verified email: it stores
// only a short non-reversible fingerprint of it, and a draft made under another email is deleted
// when the next person verifies theirs. Every storage call is wrapped: a browser with storage
// switched off or full simply does not autosave.

export const AUTOSAVE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const VERSION = 2; // 1 kept name and phone: those drafts are deleted on read

export const draftKey = (jobId: string) => `apply:${jobId}`;

interface Stored {
  v: number;
  savedAt: number;
  /** Fingerprint of the verified email the draft was made under (not the address). */
  owner: string;
  answers: AnswerMap;
}

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** FNV-1a 53-bit over the lower-cased address: tells two people apart, cannot give the address back. */
export function ownerOf(email: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 0xdeadbeef;
  for (const ch of email.trim().toLowerCase()) {
    const c = ch.codePointAt(0) ?? 0;
    h1 = Math.imul(h1 ^ c, 16777619) >>> 0;
    h2 = Math.imul(h2 ^ c, 2246822519) >>> 0;
  }
  return `${h1.toString(36)}${h2.toString(36)}`;
}

/** The ids of the questions whose answers must not be kept in the browser. */
export function unsavedIds(schema: FormSchema): Set<string> {
  const ids = new Set<string>();
  for (const section of schema.sections) {
    for (const q of section.items) {
      if (q.pii !== "none" || q.system || q.type === "compensation" || q.type === "file") {
        ids.add(q.id);
      }
    }
  }
  return ids;
}

export function saveDraft(
  jobId: string,
  schema: FormSchema,
  answers: AnswerMap,
  email: string,
  now: number = Date.now(),
): void {
  const store = storage();
  if (!store) return;
  try {
    const skip = unsavedIds(schema);
    const kept: AnswerMap = {};
    for (const [id, value] of Object.entries(answers)) if (!skip.has(id)) kept[id] = value;
    const body: Stored = { v: VERSION, savedAt: now, owner: ownerOf(email), answers: kept };
    store.setItem(draftKey(jobId), JSON.stringify(body));
  } catch {
    // storage full or blocked: carry on without autosave
  }
}

export function clearDraft(jobId: string): void {
  try {
    storage()?.removeItem(draftKey(jobId));
  } catch {
    // nothing to do
  }
}

/** The saved answers, or null when there are none, they are over a day old, belong to another email, or cannot be read. */
export function loadDraft(
  jobId: string,
  email: string,
  now: number = Date.now(),
): AnswerMap | null {
  const store = storage();
  if (!store) return null;
  try {
    const raw = store.getItem(draftKey(jobId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Stored> | null;
    if (
      !parsed ||
      parsed.v !== VERSION ||
      parsed.owner !== ownerOf(email) ||
      typeof parsed.savedAt !== "number" ||
      !parsed.answers ||
      typeof parsed.answers !== "object" ||
      now - parsed.savedAt > AUTOSAVE_MAX_AGE_MS ||
      parsed.savedAt > now + 60_000
    ) {
      clearDraft(jobId);
      return null;
    }
    return parsed.answers;
  } catch {
    clearDraft(jobId);
    return null;
  }
}
