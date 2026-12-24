import { z } from "zod";

/** Marks are typed as text and sent as a number: 0 to the maximum with at most one decimal (H10). */
export const MARKS_PATTERN = /^\d{1,5}(\.\d)?$/;
export const REMARK_MAX = 1000;
export const REASON_MAX = 1000;

/** The first problem with a typed mark, or null. The server stays the authority. */
export function marksProblem(text: string, max: number | null): string | null {
  const value = text.trim();
  if (value === "") return "Enter the marks";
  if (!MARKS_PATTERN.test(value)) return "Use a number with at most one decimal";
  if (max !== null && Number(value) > max) return `Cannot be more than ${max}`;
  return null;
}

/** "7" and "7.5" become numbers; anything the pattern refuses ("7.55", "7,5") becomes null. */
export function marksToNumber(text: string): number | null {
  const value = text.trim();
  return MARKS_PATTERN.test(value) ? Number(value) : null;
}

export function scoreSchema(
  max: number | null,
  labels: string[],
  needsReason: boolean,
  waiverNeedsReason = false,
) {
  return z
    .object({
      attended: z.boolean(),
      marks: z.string(),
      setLabel: z.string(),
      remark: z.string().max(REMARK_MAX, `Use ${REMARK_MAX} characters or fewer`),
      correctionReason: z.string().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
    })
    .superRefine((v, ctx) => {
      if (v.attended) {
        const problem = marksProblem(v.marks, max);
        if (problem) ctx.addIssue({ code: "custom", path: ["marks"], message: problem });
        if (labels.length > 0 && v.setLabel === "") {
          ctx.addIssue({
            code: "custom",
            path: ["setLabel"],
            message: "Choose the test set used",
          });
        }
      }
      if (waiverNeedsReason && !v.attended && v.remark.trim() === "") {
        ctx.addIssue({
          code: "custom",
          path: ["remark"],
          message: "Give the reason, for example: test waived",
        });
      }
      if (needsReason && v.correctionReason.trim() === "") {
        ctx.addIssue({
          code: "custom",
          path: ["correctionReason"],
          message: "Give a reason for the correction",
        });
      }
    });
}

export type ScoreFormValues = z.infer<ReturnType<typeof scoreSchema>>;
