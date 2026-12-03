import { z } from "zod";

/** Same limits as the server (apps.assessments.services); the server stays the authority. */
export const MARKS_CEILING = 99999.9;
export const INSTRUCTIONS_MAX = 10_000;
export const LABEL_MAX = 60;

export interface TestSetFormValues {
  maxMarks: string;
  passMarks: string;
  instructions: string;
}

/** A number with at most one decimal place (H10), or null for blank. */
export function parseMarks(text: string): number | null | "invalid" {
  const t = text.trim();
  if (t === "") return null;
  if (!/^\d+(\.\d)?$/.test(t)) return "invalid";
  const n = Number(t);
  return Number.isFinite(n) ? n : "invalid";
}

export const testSetSchema = z
  .object({
    maxMarks: z.string(),
    passMarks: z.string(),
    instructions: z
      .string()
      .max(INSTRUCTIONS_MAX, `Use ${INSTRUCTIONS_MAX.toLocaleString("en-IN")} characters or fewer`),
  })
  .superRefine((v, ctx) => {
    const max = parseMarks(v.maxMarks);
    if (max === null) {
      ctx.addIssue({ code: "custom", path: ["maxMarks"], message: "Enter the maximum marks" });
    } else if (max === "invalid") {
      ctx.addIssue({
        code: "custom",
        path: ["maxMarks"],
        message: "Enter a number with at most one decimal place, for example 50 or 62.5",
      });
    } else if (max <= 0) {
      ctx.addIssue({
        code: "custom",
        path: ["maxMarks"],
        message: "Maximum marks must be more than zero",
      });
    } else if (max > MARKS_CEILING) {
      ctx.addIssue({
        code: "custom",
        path: ["maxMarks"],
        message: `Use ${MARKS_CEILING} or fewer`,
      });
    }
    const pass = parseMarks(v.passMarks);
    if (pass === "invalid") {
      ctx.addIssue({
        code: "custom",
        path: ["passMarks"],
        message: "Enter a number with at most one decimal place, or leave it blank",
      });
    } else if (pass !== null && typeof max === "number" && pass > max) {
      ctx.addIssue({
        code: "custom",
        path: ["passMarks"],
        message: "The pass mark cannot be more than the maximum marks",
      });
    }
  });

export function marksText(n: number | null): string {
  return n === null ? "" : n.toFixed(1).replace(/\.0$/, "");
}

export const uploadSchema = z.object({
  label: z
    .string()
    .trim()
    .min(1, "Give the paper a label, for example Set A")
    .max(LABEL_MAX, `Use ${LABEL_MAX} characters or fewer`),
});
