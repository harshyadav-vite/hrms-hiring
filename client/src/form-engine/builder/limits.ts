// The engine's size caps (50 sections, 200 questions, 100 options, 20 conditions, 50 `in` values) as
// "may I add more?" answers with a plain-English reason. The numbers come from `LIMITS` (engine constants).
import type { Condition, ConditionGroup, FormSchema, KnockoutRule, Question } from "../schema";
import { LIMITS } from "./rules";

export type Room = { ok: true } | { ok: false; reason: string };
const yes: Room = { ok: true };

export function questionCount(schema: FormSchema): number {
  return schema.sections.reduce((n, s) => n + s.items.length, 0);
}

export function sectionRoom(schema: FormSchema, adding = 1): Room {
  return schema.sections.length + adding > LIMITS.sections
    ? { ok: false, reason: `A form can have at most ${LIMITS.sections} sections.` }
    : yes;
}

export function questionRoom(schema: FormSchema, adding = 1): Room {
  return questionCount(schema) + adding > LIMITS.questionsTotal
    ? { ok: false, reason: `A form can have at most ${LIMITS.questionsTotal} questions.` }
    : yes;
}

export function optionRoom(question: Pick<Question, "options">): Room {
  return (question.options?.length ?? 0) + 1 > LIMITS.options
    ? { ok: false, reason: `A question can have at most ${LIMITS.options} options.` }
    : yes;
}

export function conditionRoom(group: ConditionGroup | null | undefined): Room {
  return (group?.all.length ?? 0) + 1 > LIMITS.conditions
    ? { ok: false, reason: `A rule can have at most ${LIMITS.conditions} conditions.` }
    : yes;
}

export function inValuesRoom(value: Condition["value"]): Room {
  return Array.isArray(value) && value.length > LIMITS.inValues
    ? { ok: false, reason: `A list of answers can hold at most ${LIMITS.inValues} values.` }
    : yes;
}

/** Why a conditions group or knockout rule being saved is over the caps, if it is. */
export function ruleRefusal(group: ConditionGroup | null | undefined, knockout?: KnockoutRule | null): string | null {
  if (group && group.all.length > LIMITS.conditions) return `A rule can have at most ${LIMITS.conditions} conditions.`;
  for (const c of group?.all ?? []) {
    const r = inValuesRoom(c.value);
    if (!r.ok) return r.reason;
  }
  if (knockout) {
    const r = inValuesRoom(knockout.value);
    if (!r.ok) return r.reason;
  }
  return null;
}
