import { z } from "zod";

/** The server stays the authority (services/decision.py); these catch typos before Save. */
export const NOTE_MAX = 2000;
export const REASON_MAX = 500;

const SCORE = /^\d{1,3}(\.\d)?$/;

/**
 * Why a score text is not acceptable, or null when it is: required, a number with at most one
 * decimal (H10), from 0 to the job's maximum.
 */
export function scoreProblem(text: string, max: number): string | null {
  const t = text.trim();
  if (t === "") return "Enter the panel's score";
  if (!SCORE.test(t)) return "Use a number with one decimal at most, like 7.5";
  const value = Number(t);
  if (value < 0 || value > max) return `Enter a score from 0 to ${max}`;
  return null;
}

export const DECISION_OPTIONS = [
  { value: "qualified", label: "Qualified" },
  { value: "not_qualified", label: "Not qualified" },
  { value: "on_hold", label: "On hold" },
] as const;

export type DecisionChoice = (typeof DECISION_OPTIONS)[number]["value"];

/**
 * @param scoreMax the job's scale
 * @param recorderId the signed-in user: must be ticked as present (H12)
 * @param isChange a decision already exists, so a reason is required
 */
export function decisionSchema(scoreMax: number, recorderId: string, isChange: boolean) {
  return z
    .object({
      decision: z.enum(["", "qualified", "not_qualified", "on_hold"]),
      score: z.string(),
      panelPresentIds: z.array(z.string()),
      note: z.string().max(NOTE_MAX, `Use ${NOTE_MAX} characters or fewer`),
      changeReason: z.string().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
    })
    .superRefine((v, ctx) => {
      if (v.decision === "") {
        ctx.addIssue({ code: "custom", path: ["decision"], message: "Choose a decision" });
      }
      const problem = scoreProblem(v.score, scoreMax);
      if (problem) ctx.addIssue({ code: "custom", path: ["score"], message: problem });
      if (v.panelPresentIds.length === 0) {
        ctx.addIssue({
          code: "custom",
          path: ["panelPresentIds"],
          message: "Tick at least one panel member who was present",
        });
      } else if (!v.panelPresentIds.includes(recorderId)) {
        ctx.addIssue({
          code: "custom",
          path: ["panelPresentIds"],
          message: "You must be ticked as present to record the decision",
        });
      }
      if (isChange && v.changeReason.trim() === "") {
        ctx.addIssue({
          code: "custom",
          path: ["changeReason"],
          message: "Say why the decision is changing",
        });
      }
    });
}

export type DecisionFormValues = z.infer<ReturnType<typeof decisionSchema>>;
