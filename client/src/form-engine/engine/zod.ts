import { z } from "zod";
import type { AnswerMap, FormSchema } from "../schema";
import { cleanAnswers, validateAnswers } from "./answers";
import { answerMessage } from "./messages";

/**
 * A zod schema for the answers of a form schema. Conditions make fields depend on each other, so the
 * rules run once over the whole answer map (the same engine the vectors prove); each problem becomes a
 * zod issue at path `[questionId]` whose `params.code` is the machine code (CONTRACTS section 7). The
 * parsed output is the cleaned answer map (hidden answers dropped, text trimmed, phone as E.164).
 * Works as a react-hook-form `zodResolver` schema because errors are keyed by question id.
 */
export function buildZodSchema(
  schema: FormSchema,
  opts?: { partial?: boolean },
): z.ZodType<AnswerMap> {
  const partial = opts?.partial ?? false;
  return z
    .record(z.string(), z.unknown())
    .superRefine((answers, ctx) => {
      const errors = validateAnswers(schema, answers, { partial });
      for (const [questionId, codes] of Object.entries(errors)) {
        for (const code of codes) {
          ctx.addIssue({
            code: "custom",
            path: [questionId],
            message: answerMessage(code),
            params: { code },
          });
        }
      }
    })
    .transform((answers) => cleanAnswers(schema, answers)) as unknown as z.ZodType<AnswerMap>;
}
