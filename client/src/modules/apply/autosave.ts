import type { AnswerMap, FormSchema } from "@/form-engine";

// Browser autosave of an application in progress (G06): answers only, kept for one day and cleared
// on submit. Never file bytes (a file answer is just its upload reference), never answers marked
// sensitive (compensation), never the verified email. Every storage call is wrapped: a browser
// with storage switched off or full simply does not autosave.

export const AUTOSAVE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const VERSION = 1;

export const draftKey = (jobId: string) => `apply:${jobId}`;

interface Stored {
  v: number;
  savedAt: number;
  answers: AnswerMap;
}

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** The ids of the questions whose answers must not be kept in the browser. */
export function unsavedIds(schema: FormSchema): Set<string> {
  const ids = new Set<string>();
  for (const section of schema.sections) {
    for (const q of section.items) {
      if (q.pii === "sensitive_pii" || q.system === "email" || q.type === "compensation") {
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
  now: number = Date.now(),
): void {
  const store = storage();
  if (!store) return;
  try {
    const skip = unsavedIds(schema);
    const kept: AnswerMap = {};
    for (const [id, value] of Object.entries(answers)) if (!skip.has(id)) kept[id] = value;
    const body: Stored = { v: VERSION, savedAt: now, answers: kept };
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

/** The saved answers, or null when there are none, they are over a day old, or they cannot be read. */
export function loadDraft(jobId: string, now: number = Date.now()): AnswerMap | null {
  const store = storage();
  if (!store) return null;
  try {
    const raw = store.getItem(draftKey(jobId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Stored> | null;
    if (
      !parsed ||
      parsed.v !== VERSION ||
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
