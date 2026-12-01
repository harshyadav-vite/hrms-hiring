// Where an item lands when moved one step up or down (buttons, Alt+arrows). Questions cross section
// borders so a keyboard user can reach every position without dragging; the locked default block is
// never a destination.
import type { FormSchema } from "../schema";
import { findQuestion, findSection, isLockedSection } from "./ops";

export type Step = -1 | 1;

export function questionStep(schema: FormSchema, id: string, dir: Step): { sectionId: string; index: number } | null {
  const found = findQuestion(schema, id);
  if (!found) return null;
  const target = found.index + dir;
  if (target >= 0 && target < found.section.items.length) return { sectionId: found.section.id, index: target };
  // across the border into the neighbouring (non-locked) section
  const neighbour = schema.sections[found.sectionIndex + dir];
  if (!neighbour || isLockedSection(schema, neighbour)) return null;
  return { sectionId: neighbour.id, index: dir === -1 ? neighbour.items.length : 0 };
}

export function sectionStep(schema: FormSchema, id: string, dir: Step): number | null {
  const found = findSection(schema, id);
  if (!found) return null;
  const target = found.index + dir;
  if (target < 0 || target >= schema.sections.length) return null;
  const at = schema.sections[target];
  if (!at || isLockedSection(schema, at)) return null;
  return target;
}

/** Plain-English position, used in live-region announcements. */
export function describeQuestionPosition(schema: FormSchema, id: string): string {
  const found = findQuestion(schema, id);
  if (!found) return "";
  const title = found.section.title.trim() || "untitled section";
  return `position ${found.index + 1} of ${found.section.items.length} in ${title}`;
}

export function describeSectionPosition(schema: FormSchema, id: string): string {
  const found = findSection(schema, id);
  return found ? `position ${found.index + 1} of ${schema.sections.length}` : "";
}

export type DropTarget =
  | { kind: "section"; index: number }
  | { kind: "question"; sectionId: string; index: number }
  | { kind: "refuse"; reason: string };

/**
 * Turn "dragged `activeId` over `overId`" into a move. The dragged item takes the place of the item it
 * is dropped on; dropping a question on a section header puts it at the end of that section. The locked
 * default block is never a target.
 */
export function resolveDrop(schema: FormSchema, activeId: string, overId: string): DropTarget {
  if (activeId === overId) return { kind: "refuse", reason: "" };
  const activeSection = findSection(schema, activeId);
  if (activeSection) {
    const overSection = findSection(schema, overId);
    const overQuestion = findQuestion(schema, overId);
    const index = overSection ? overSection.index : overQuestion ? overQuestion.sectionIndex : -1;
    if (index < 0) return { kind: "refuse", reason: "" };
    const target = schema.sections[index];
    if (target && isLockedSection(schema, target)) return { kind: "refuse", reason: "Nothing can be placed before the default block." };
    return { kind: "section", index };
  }
  const activeQuestion = findQuestion(schema, activeId);
  if (!activeQuestion) return { kind: "refuse", reason: "" };
  const overQuestion = findQuestion(schema, overId);
  if (overQuestion) {
    if (isLockedSection(schema, overQuestion.section)) return { kind: "refuse", reason: "Nothing can be moved into the default block." };
    return { kind: "question", sectionId: overQuestion.section.id, index: overQuestion.index };
  }
  const overSection = findSection(schema, overId);
  if (overSection) {
    if (isLockedSection(schema, overSection.section)) return { kind: "refuse", reason: "Nothing can be moved into the default block." };
    return { kind: "question", sectionId: overSection.section.id, index: overSection.section.items.length };
  }
  return { kind: "refuse", reason: "" };
}
