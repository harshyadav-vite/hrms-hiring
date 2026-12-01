import type { AnswerMap, FormSchema, Question } from "../schema";
import { isEmptyAnswer } from "./rules";
import { coerceNumber, isIsoDate, isNumber, isRec, normText, stripText } from "./values";

/**
 * Conditions (AND groups, AS-12), visibility and knockout evaluation. Twin of
 * `server/apps/forms/engine/logic.py`; the header there states the semantics.
 */

function scalarEq(a: unknown, b: unknown): boolean {
  if (typeof a === "boolean" || typeof b === "boolean") {
    return typeof a === "boolean" && typeof b === "boolean" && a === b;
  }
  if (isNumber(a) && isNumber(b)) return a === b;
  if (typeof a === "string" && typeof b === "string") return a === b;
  return false;
}

/** The answer reduced to what operators compare; null when unanswered. */
export function comparable(q: Question, raw: unknown): unknown {
  if (isEmptyAnswer(q.type, raw)) return null;
  if (q.type === "multiple_choice") {
    return isRec(raw) && typeof raw.optionId === "string" ? stripText(raw.optionId) : null;
  }
  if (q.type === "compensation") return isRec(raw) ? coerceNumber(raw.amount) : null;
  if (q.type === "number" || q.type === "linear_scale") {
    const n = coerceNumber(raw);
    return n !== null ? n : raw;
  }
  if (typeof raw === "string") return normText(raw);
  return raw;
}

function isIn(a: unknown, values: unknown): boolean {
  if (a === null || !Array.isArray(values)) return false;
  const items: unknown[] = Array.isArray(a) ? a : [a];
  return items.some((x) => values.some((y) => scalarEq(x, y)));
}

function equals(a: unknown, v: unknown): boolean {
  if (a === null) return false;
  if (Array.isArray(a)) {
    if (!a.every((x) => typeof x === "string")) return false;
    const want = Array.isArray(v) ? v : [v];
    const left = new Set(a.map(String));
    const right = new Set(want.map(String));
    return left.size === right.size && [...left].every((x) => right.has(x));
  }
  return scalarEq(a, v);
}

function order(a: unknown, v: unknown, op: string): boolean {
  let cmp: number;
  if (isNumber(a) && isNumber(v)) cmp = a === v ? 0 : a < v ? -1 : 1;
  else if (typeof a === "string" && typeof v === "string" && isIsoDate(a) && isIsoDate(v)) {
    cmp = a === v ? 0 : a < v ? -1 : 1;
  } else return false;
  if (op === "gt") return cmp > 0;
  if (op === "gte") return cmp >= 0;
  if (op === "lt") return cmp < 0;
  return cmp <= 0;
}

export function evaluate(op: string, value: unknown, a: unknown): boolean {
  switch (op) {
    case "is_answered":
      return a !== null;
    case "is_empty":
      return a === null;
    case "equals":
      return equals(a, value);
    case "not_equals":
      return !equals(a, value);
    case "in":
      return isIn(a, value);
    case "not_in":
      return !isIn(a, value);
    case "contains":
      if (a === null) return false;
      if (Array.isArray(a)) return a.some((x) => scalarEq(x, value));
      return typeof a === "string" && typeof value === "string" && a.includes(value);
    case "gt":
    case "gte":
    case "lt":
    case "lte":
      return order(a, value, op);
    default:
      return false;
  }
}

interface Group {
  all?: { questionId: string; op: string; value?: unknown }[];
}

function groupHolds(
  group: Group | null | undefined,
  effective: Record<string, unknown>,
  types: Map<string, Question>,
): boolean {
  if (!group || !Array.isArray(group.all)) return true;
  for (const c of group.all) {
    const q = types.get(c.questionId);
    const a = q ? comparable(q, effective[c.questionId]) : null;
    if (!evaluate(c.op, c.value, a)) return false;
  }
  return true;
}

export interface Visibility {
  questions: Set<string>;
  sections: Set<string>;
  effective: Record<string, unknown>;
}

/** Visible question ids, visible section ids and the answers of visible questions. */
export function visibility(
  schema: FormSchema,
  answers: AnswerMap | Record<string, unknown>,
): Visibility {
  const given: Record<string, unknown> = isRec(answers) ? answers : {};
  const types = new Map<string, Question>();
  for (const s of schema.sections) for (const q of s.items) types.set(q.id, q);
  const questions = new Set<string>();
  const sections = new Set<string>();
  const effective: Record<string, unknown> = {};
  for (const s of schema.sections) {
    const sectionOn = groupHolds(s.conditions, effective, types);
    if (sectionOn) sections.add(s.id);
    for (const q of s.items) {
      if (sectionOn && groupHolds(q.conditions, effective, types)) {
        questions.add(q.id);
        if (Object.prototype.hasOwnProperty.call(given, q.id)) effective[q.id] = given[q.id];
      }
    }
  }
  return { questions, sections, effective };
}

export function knockoutFlags(
  schema: FormSchema,
  answers: AnswerMap | Record<string, unknown>,
): { questionId: string; label: string }[] {
  const { questions, effective } = visibility(schema, answers);
  const flags: { questionId: string; label: string }[] = [];
  for (const s of schema.sections) {
    for (const q of s.items) {
      const rule = q.knockout;
      if (!rule || !questions.has(q.id)) continue;
      const a = comparable(q, effective[q.id]);
      if (a !== null && evaluate(rule.op, rule.value, a)) {
        flags.push({ questionId: q.id, label: rule.label });
      }
    }
  }
  return flags;
}
