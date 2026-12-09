import { z } from "zod";

/** The server stays the authority (services/decision.py, services/salary.py); these catch typos. */
export const NOTE_MAX = 2000;
export const REASON_MAX = 500;
export const SALARY_NOTE_MAX = 500;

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

export const SALARY_BASIS_OPTIONS = [
  { value: "per_month", label: "Per month" },
  { value: "per_annum", label: "Per annum" },
  { value: "ctc_per_annum", label: "CTC per annum" },
] as const;

/** What the decision that counts says now (to tell a real change from a repeat). */
export interface ExistingDecision {
  decision: string;
  score: string;
  note: string;
  panelPresentIds: string[];
}

export interface DecisionValuesLike {
  decision: string;
  score: string;
  note: string;
  panelPresentIds: string[];
}

/** True when the form says what the current entry already says (a repeat the server refuses). */
export function isUnchanged(v: DecisionValuesLike, existing: ExistingDecision | null): boolean {
  if (existing === null) return false;
  const same = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));
  return (
    v.decision === existing.decision &&
    Number(v.score) === Number(existing.score) &&
    v.note.trim() === existing.note.trim() &&
    same(v.panelPresentIds, existing.panelPresentIds)
  );
}

/**
 * @param scoreMax the job's scale
 * @param recorderId the signed-in user: must be ticked as present (H12)
 * @param existing the entry that counts now: a change needs a reason; a repeat saves nothing
 * @param salaryExists a salary was forwarded already, so another figure is a correction
 */
export function decisionSchema(
  scoreMax: number,
  recorderId: string,
  existing: ExistingDecision | null,
  salaryExists = false,
) {
  return z
    .object({
      decision: z.enum(["", "qualified", "not_qualified", "on_hold"]),
      score: z.string(),
      panelPresentIds: z.array(z.string()),
      note: z.string().max(NOTE_MAX, `Use ${NOTE_MAX} characters or fewer`),
      changeReason: z.string().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
      salaryAmount: z.number().int().positive().nullable(),
      salaryBasis: z.enum(["", "per_month", "per_annum", "ctc_per_annum"]),
      salaryNote: z.string().max(SALARY_NOTE_MAX, `Use ${SALARY_NOTE_MAX} characters or fewer`),
      salaryCorrectionReason: z.string().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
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
      const sendsSalary = v.decision === "qualified" && v.salaryAmount !== null;
      const unchanged = isUnchanged(v, existing);
      if (existing !== null && !unchanged && v.changeReason.trim() === "") {
        ctx.addIssue({
          code: "custom",
          path: ["changeReason"],
          message: "Say why the decision is changing",
        });
      }
      if (existing !== null && unchanged && !sendsSalary) {
        ctx.addIssue({
          code: "custom",
          path: ["decision"],
          message: "Change something to save a new entry",
        });
      }
      if (sendsSalary) {
        if (v.salaryBasis === "") {
          ctx.addIssue({
            code: "custom",
            path: ["salaryBasis"],
            message: "Choose how the amount is counted",
          });
        }
        if (salaryExists && v.salaryCorrectionReason.trim() === "") {
          ctx.addIssue({
            code: "custom",
            path: ["salaryCorrectionReason"],
            message: "Say why the figure is being corrected",
          });
        }
      }
    });
}

export type DecisionFormValues = z.infer<ReturnType<typeof decisionSchema>>;
