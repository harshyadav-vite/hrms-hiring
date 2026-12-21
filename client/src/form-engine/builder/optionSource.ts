// Filling a choice question from a master list (U55): which option ids a list's items get, and the question
// patch that results. Pure, so the editor, the store tests and the demo seed agree on the id rule.
import type { Option, OptionSource, Question } from "../schema";
import { newId } from "./ids";
import { LIMITS } from "./rules";

/** A master row (answer-list item or qualification) as the builder sees it. */
export interface ListItem {
  id: string;
  label: string;
}

/**
 * The option id of a master row: `"o"` + the last 12 hex digits of its id. Row ids are UUIDv7 whose first
 * digits are a timestamp (rows made in one import share them); the last 48 bits are the random part. The
 * same row always gives the same id, so a Refresh keeps the ids of unchanged items and answers given to an
 * older version still match. The server's demo seed uses the same rule (`apps/ops/demo/content.py`).
 */
export function listOptionId(rowId: string): string {
  const hex = rowId.replace(/[^0-9a-f]/gi, "").toLowerCase();
  return `o${hex.slice(-12).padStart(12, "0")}`;
}

/**
 * Options for `items`: derived ids, at most 100, labels as the list has them. Two rows of one list (or a row
 * and an option already on the question) share a derived id with odds of about 2^-48 per pair; the later
 * option then gets a fresh random id, which only costs it the "same row, same id" stability on a Refresh.
 */
export function optionsFromItems(
  items: readonly ListItem[],
  taken: ReadonlySet<string> = new Set(),
): Option[] {
  const used = new Set(taken);
  const out: Option[] = [];
  for (const item of items.slice(0, LIMITS.options)) {
    let id = listOptionId(item.id);
    if (used.has(id)) id = newId("o", used);
    used.add(id);
    out.push({ id, label: item.label.slice(0, LIMITS.label) });
  }
  return out;
}

export const QUALIFICATIONS_NAME = "Qualifications";

export function sameSource(a: OptionSource | undefined, b: OptionSource | undefined): boolean {
  return a !== undefined && b !== undefined && a.type === b.type && a.id === b.id;
}

/** Items that did not fit (the list has more than a question can hold). */
export function overflow(items: readonly ListItem[]): number {
  return Math.max(0, items.length - LIMITS.options);
}

/** True for a question that may be filled from a list. */
export function canFillFromList(q: Pick<Question, "type">): boolean {
  return q.type === "multiple_choice" || q.type === "checkboxes" || q.type === "dropdown";
}

/** `optionSource.id` of the Qualifications list: one list per company, so no row id (server: `QUALIFICATIONS_SOURCE_ID`). */
export const QUALIFICATIONS_SOURCE_ID = "00000000-0000-0000-0000-000000000000";

export function qualificationsSource(): OptionSource {
  return { type: "qualifications", id: QUALIFICATIONS_SOURCE_ID, name: QUALIFICATIONS_NAME };
}
