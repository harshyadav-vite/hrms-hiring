import { z } from "zod";
import type { Requisition, RequisitionInput, RequisitionReason } from "@/api/hooks/requisitions";

// Same limits and rules as the server (apps.requisitions.services._common); the server stays the authority.
export const LIMITS = {
  roleTitle: 200,
  grade: 60,
  replacingWhom: 200,
  justification: 5000,
} as const;
export const MAX_OPENINGS = 1000;

export const REASON_OPTIONS: { value: RequisitionReason; label: string }[] = [
  { value: "new_role", label: "New role" },
  { value: "replacement", label: "Replacement" },
];

/** Values as the form holds them: openings is typed text, money is an integer or null, the date is ISO or "". */
export interface RequisitionFormValues {
  department: string;
  roleTitle: string;
  reason: RequisitionReason;
  openings: string;
  grade: string;
  replacingWhom: string;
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
    reason: z.enum(["new_role", "replacement"]),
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
  });

export const emptyValues: RequisitionFormValues = {
  department: "",
  roleTitle: "",
  reason: "new_role",
  openings: "1",
  grade: "",
  replacingWhom: "",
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
    justification: r.justification,
    budgetMin: r.budgetMin,
    budgetMax: r.budgetMax,
    targetJoining: r.targetJoining ?? "",
  };
}

/** Request body: trimmed text, a number for openings, null for an empty date. A new role sends no "replacing whom". */
export function toInput(v: RequisitionFormValues): RequisitionInput {
  return {
    department: v.department,
    roleTitle: v.roleTitle.trim(),
    grade: v.grade.trim(),
    openings: Number(v.openings),
    reason: v.reason,
    replacingWhom: v.reason === "replacement" ? v.replacingWhom.trim() : "",
    justification: v.justification.trim(),
    budgetMin: v.budgetMin,
    budgetMax: v.budgetMax,
    targetJoining: v.targetJoining === "" ? null : v.targetJoining,
  };
}
