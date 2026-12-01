import type { AnswerMap, FormSchema } from "../schema";
import { PARTIAL_SKIPPED } from "./constants";
import { visibility } from "./logic";
import { EMPTY, processAnswer } from "./rules";
import { isRec } from "./values";

/** validateAnswers and cleanAnswers. Twin of `server/apps/forms/engine/answers.py`. */

export function visibleQuestionIds(
  schema: FormSchema,
  answers: AnswerMap | Record<string, unknown>,
): Set<string> {
  return visibility(schema, answers).questions;
}

/**
 * {questionId: [error codes]} for visible questions only; {} means the answers are fine. `partial`
 * is for drafts: completeness rules (required, min_rows, min_selected, must_be_true) are skipped,
 * every format rule still applies.
 */
export function validateAnswers(
  schema: FormSchema,
  answers: AnswerMap | Record<string, unknown>,
  opts: { partial?: boolean } = {},
): Record<string, string[]> {
  const given: Record<string, unknown> = isRec(answers) ? answers : {};
  const { questions } = visibility(schema, given);
  const errors: Record<string, string[]> = {};
  for (const s of schema.sections) {
    for (const q of s.items) {
      if (!questions.has(q.id)) continue;
      let { codes } = processAnswer(q, given[q.id]);
      if (opts.partial) codes = codes.filter((c) => !PARTIAL_SKIPPED.includes(c));
      if (codes.length > 0) errors[q.id] = codes;
    }
  }
  return errors;
}

/** Drop hidden, unknown and empty answers; normalise the rest (trim, E.164 phone, numbers). */
export function cleanAnswers(
  schema: FormSchema,
  answers: AnswerMap | Record<string, unknown>,
): AnswerMap {
  if (!isRec(answers)) return {};
  const { questions } = visibility(schema, answers);
  const cleaned: Record<string, unknown> = {};
  for (const s of schema.sections) {
    for (const q of s.items) {
      if (!questions.has(q.id) || !Object.prototype.hasOwnProperty.call(answers, q.id)) continue;
      const { cleaned: value } = processAnswer(q, answers[q.id]);
      if (value !== EMPTY) cleaned[q.id] = value;
    }
  }
  return cleaned as AnswerMap;
}
