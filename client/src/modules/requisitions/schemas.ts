import { z } from "zod";
import {
  REASON_VALUES,
  type Requisition,
  type RequisitionInput,
  type RequisitionReason,
} from "@/api/hooks/requisitions";

// Same limits and rules as the server (apps.requisitions.services._common); the server stays the authority.
export const LIMITS = {
  roleTitle: 200,
  grade: 60,
  replacingWhom: 200,
  formerEmployeeName: 200,
  formerEmployeeId: 40,
  justification: 5000,
} as const;

/** Same pattern as the server: a code, starting with a letter or digit. */
const FORMER_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9 ./_-]*$/;
// eslint-disable-next-line no-control-regex -- control characters are exactly what is refused
const FORMER_NAME_FORBIDDEN = /[<>\u0000-\u001f\u007f]/;
export const MAX_OPENINGS = 1000;

// A Record over the type, so a reason added to RequisitionReason without a label is a type error.
const REASON_LABELS: Record<RequisitionReason, string> = {
  new_role: "New role",
  replacement: "Replacement",
  rehire: "Rehire",
};

/** The one list of reasons: the form, the list filter, the chips and the detail page all read it. */
export const REASON_OPTIONS: { value: RequisitionReason; label: string }[] = REASON_VALUES.map(
  (value) => ({ value, label: REASON_LABELS[value] }),
);

/** Values as the form holds them: openings is typed text, money is an integer or null, the date is ISO or "". */
export interface RequisitionFormValues {
  department: string;
  roleTitle: string;
  reason: RequisitionReason;
  openings: string;
  grade: string;
  replacingWhom: string;
  formerEmployeeName: string;
  formerEmployeeId: string;
  justification: string;
  budgetMin: number | null;
  budgetMax: number | null;
  targetJoining: string;
}

export const requisitionSchema = z
  .object({
    department: z.string().min(1, "Choose a department"),
    roleTitle: z
      .string()
      .trim()
      .min(1, "Enter the role title")
      .max(LIMITS.roleTitle, `Use ${LIMITS.roleTitle} characters or fewer`),
    reason: z.enum(REASON_VALUES),
    openings: z
      .string()
      .trim()
      .min(1, "Enter how many people you need")
      .refine((v) => /^\d+$/.test(v), "Enter a whole number")
      .refine((v) => Number(v) >= 1, "At least 1 opening")
      .refine((v) => Number(v) <= MAX_OPENINGS, `At most ${MAX_OPENINGS} openings`),
    grade: z.string().trim().max(LIMITS.grade, `Use ${LIMITS.grade} characters or fewer`),
    replacingWhom: z
      .string()
      .trim()
      .max(LIMITS.replacingWhom, `Use ${LIMITS.replacingWhom} characters or fewer`),
    formerEmployeeName: z
      .string()
      .trim()
      .max(LIMITS.formerEmployeeName, `Use ${LIMITS.formerEmployeeName} characters or fewer`),
    formerEmployeeId: z
      .string()
      .trim()
      .max(LIMITS.formerEmployeeId, `Use ${LIMITS.formerEmployeeId} characters or fewer`),
    justification: z
      .string()
      .trim()
      .max(LIMITS.justification, `Use ${LIMITS.justification} characters or fewer`),
    budgetMin: z.number().int().min(0, "Enter a positive amount").nullable(),
    budgetMax: z.number().int().min(0, "Enter a positive amount").nullable(),
    targetJoining: z.string(),
  })
  .superRefine((v, ctx) => {
    if (v.budgetMin !== null && v.budgetMax !== null && v.budgetMin > v.budgetMax) {
      ctx.addIssue({
        code: "custom",
        path: ["budgetMax"],
        message: "The highest budget cannot be lower than the lowest",
      });
    }
    if (v.reason === "replacement") {
      // F01: a replacement says why, at what level and whom it replaces.
      const need = [
        ["justification", "Explain why this replacement is needed"],
        ["grade", "Enter the grade or level"],
        ["replacingWhom", "Enter whom this role replaces"],
      ] as const;
      for (const [field, message] of need) {
        if (v[field] === "") ctx.addIssue({ code: "custom", path: [field], message });
      }
    }
    if (v.reason === "rehire") {
      // A rehire names the former employee and says why.
      if (v.justification === "") {
        ctx.addIssue({
          code: "custom",
          path: ["justification"],
          message: "Explain why this person is being rehired",
        });
      }
      if (v.formerEmployeeName === "") {
        ctx.addIssue({
          code: "custom",
          path: ["formerEmployeeName"],
          message: "Enter the former employee's name",
        });
      } else if (FORMER_NAME_FORBIDDEN.test(v.formerEmployeeName)) {
        ctx.addIssue({
          code: "custom",
          path: ["formerEmployeeName"],
          message: "Use letters, spaces and ordinary punctuation only",
        });
      }
      if (v.formerEmployeeId === "") {
        ctx.addIssue({
          code: "custom",
          path: ["formerEmployeeId"],
          message: "Enter the former employee ID",
        });
      } else if (!FORMER_ID_PATTERN.test(v.formerEmployeeId)) {
        ctx.addIssue({
          code: "custom",
          path: ["formerEmployeeId"],
          message: "Use letters, digits, spaces and - / _ . only, starting with a letter or digit",
        });
      }
    }
  });

export const emptyValues: RequisitionFormValues = {
  department: "",
  roleTitle: "",
  reason: "new_role",
  openings: "1",
  grade: "",
  replacingWhom: "",
  formerEmployeeName: "",
  formerEmployeeId: "",
  justification: "",
  budgetMin: null,
  budgetMax: null,
  targetJoining: "",
};

export function toFormValues(r: Requisition): RequisitionFormValues {
  return {
    department: r.departmentId,
    roleTitle: r.roleTitle,
    reason: r.reason,
    openings: String(r.openings),
    grade: r.grade,
    replacingWhom: r.replacingWhom,
    formerEmployeeName: r.formerEmployeeName,
    formerEmployeeId: r.formerEmployeeId,
    justification: r.justification,
    budgetMin: r.budgetMin,
    budgetMax: r.budgetMax,
    targetJoining: r.targetJoining ?? "",
  };
}

/** Request body: trimmed text, a number for openings, null for an empty date. Only the fields of the chosen reason are sent; the others go as empty text. */
export function toInput(v: RequisitionFormValues): RequisitionInput {
  return {
    department: v.department,
    roleTitle: v.roleTitle.trim(),
    grade: v.grade.trim(),
    openings: Number(v.openings),
    reason: v.reason,
    replacingWhom: v.reason === "replacement" ? v.replacingWhom.trim() : "",
    formerEmployeeName: v.reason === "rehire" ? v.formerEmployeeName.trim() : "",
    formerEmployeeId: v.reason === "rehire" ? v.formerEmployeeId.trim() : "",
    justification: v.justification.trim(),
    budgetMin: v.budgetMin,
    budgetMax: v.budgetMax,
    targetJoining: v.targetJoining === "" ? null : v.targetJoining,
  };
}
