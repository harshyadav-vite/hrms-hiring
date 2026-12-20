import { arrayMove } from "@dnd-kit/sortable";
import { MASTER_LIMITS, type ItemInput } from "@/api/hooks/masterLists";

/** One row of the editor. `key` is client-only and stable while the dialog is open; `id` is the server id. */
export interface DraftItem {
  key: string;
  id?: string;
  label: string;
}

let counter = 0;
export const newItemKey = (): string => `item-${(counter += 1)}`;

export const blankItem = (): DraftItem => ({ key: newItemKey(), label: "" });

export function moveItem(items: DraftItem[], from: number, to: number): DraftItem[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items;
  return arrayMove(items, from, to);
}

const tidy = (s: string) => s.replace(/\s+/g, " ").trim();

/** Blank rows are dropped on save (the server refuses empty items). */
export function toInputs(items: DraftItem[]): ItemInput[] {
  return items
    .filter((i) => tidy(i.label) !== "")
    .map((i) => ({ ...(i.id ? { id: i.id } : {}), label: tidy(i.label) }));
}

/** Per-row problems keyed by item key: too long, or the same text as an earlier row (ignoring case). */
export function itemProblems(items: DraftItem[]): Record<string, string> {
  const out: Record<string, string> = {};
  const seen = new Map<string, number>();
  items.forEach((item, index) => {
    const text = tidy(item.label);
    if (!text) return;
    if (text.length > MASTER_LIMITS.answerListItemLabel) {
      out[item.key] = `Use ${MASTER_LIMITS.answerListItemLabel} characters or fewer`;
      return;
    }
    const first = seen.get(text.toLowerCase());
    if (first !== undefined) out[item.key] = `Same as item ${first + 1}`;
    else seen.set(text.toLowerCase(), index);
  });
  return out;
}

/** True when the saved items differ in text or order from the drafts (blank rows ignored). */
export function itemsChanged(saved: ItemInput[], drafts: DraftItem[]): boolean {
  const now = toInputs(drafts);
  return (
    saved.length !== now.length ||
    saved.some((s, i) => s.label !== now[i]?.label || s.id !== now[i]?.id)
  );
}
