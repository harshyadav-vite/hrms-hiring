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
