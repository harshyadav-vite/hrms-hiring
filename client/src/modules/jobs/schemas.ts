import { z } from "zod";
import type {
  ExperienceValue,
  JobDetail,
  JobDetailsChange,
  JobRound,
  JobSettingsChange,
  JobVisibility,
} from "@/api/hooks/jobs";
import { richTextProblem } from "@/shared/components/rich-text/limits";
import { normaliseHtml } from "@/shared/components/rich-text/sanitize";

// Limits mirror the server (apps/jobs/services); the server stays the authority.
export const MAX_TITLE = 200;
// Description, responsibilities and requirements are sanitised HTML now: the 20,000 limit counts
// visible characters and the rich-text limits (HTML size, tags, lists, nesting) apply as well.
export { MAX_TEXT } from "@/shared/components/rich-text/limits";
export const MAX_OPENINGS = 10_000;
export const MAX_SKILLS = 30;
export const MAX_SKILL_LEN = 60;
export const MAX_ROUNDS = 10;
export const MAX_ROUND_NAME = 60;
export const MAX_CONFIRMATION = 2_000;
export const MIN_PANEL = 2;

/** Editing these on an approved, published or paused post sends it back to review (AS-127). */
export const RE_REVIEW_KEYS = [
  "title",
  "description",
  "responsibilities",
  "requirements",
  "salaryMin",
  "salaryMax",
  "showSalary",
] as const;

export const RE_REVIEW_LABELS: Record<(typeof RE_REVIEW_KEYS)[number], string> = {
  title: "title",
  description: "description",
  responsibilities: "responsibilities",
  requirements: "requirements",
  salaryMin: "salary",
  salaryMax: "salary",
  showSalary: "salary visibility",
};

const slugPattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export interface DetailsFormValues {
  title: string;
  slug: string;
  requisitionId: string;
  locationIds: string[];
  employmentTypeId: string;
  expMin: ExperienceValue | null;
  expMax: ExperienceValue | null;
  openings: string;
  salaryMin: number | null;
  salaryMax: number | null;
  showSalary: boolean;
  /** Sanitised HTML (the server's job-text allow-list), "" when empty. */
  description: string;
  responsibilities: string;
  requirements: string;
  skills: string[];
  hiringManagerId: string;
  recruiterIds: string[];
  closingDate: string;
}

const richText = z.string().superRefine((value, ctx) => {
  const problem = richTextProblem(value);
  if (problem) ctx.addIssue({ code: "custom", message: problem });
});

const months = (e: ExperienceValue) => e.years * 12 + e.months;

export const detailsSchema = z
  .object({
    title: z.string().trim().min(1, "Enter a job title").max(MAX_TITLE, `Use ${MAX_TITLE} characters or fewer`),
    slug: z
      .string()
      .trim()
      .refine((v) => v === "" || (v.length >= 3 && v.length <= 100 && slugPattern.test(v)), {
        message: "Use 3 to 100 lowercase letters, digits and hyphens",
      }),
    requisitionId: z.string(),
    locationIds: z.array(z.string()),
    employmentTypeId: z.string(),
    expMin: z.object({ years: z.number(), months: z.number() }).nullable(),
    expMax: z.object({ years: z.number(), months: z.number() }).nullable(),
    openings: z
      .string()
      .trim()
      .refine((v) => /^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= MAX_OPENINGS, {
        message: `Enter a whole number from 1 to ${MAX_OPENINGS.toLocaleString("en-IN")}`,
      }),
    salaryMin: z.number().int().nonnegative().nullable(),
    salaryMax: z.number().int().nonnegative().nullable(),
    showSalary: z.boolean(),
    description: richText,
    responsibilities: richText,
    requirements: richText,
    skills: z
      .array(z.string().trim().min(1).max(MAX_SKILL_LEN, `Each skill can be ${MAX_SKILL_LEN} characters at most`))
      .max(MAX_SKILLS, `Add at most ${MAX_SKILLS} skills`),
    hiringManagerId: z.string(),
    recruiterIds: z.array(z.string()),
    closingDate: z.string().refine((v) => v === "" || /^\d{4}-\d{2}-\d{2}$/.test(v), {
      message: "Enter a real date as DD-MM-YYYY",
    }),
  })
  .superRefine((v, ctx) => {
    if (v.salaryMin !== null && v.salaryMax !== null && v.salaryMin > v.salaryMax) {
      ctx.addIssue({
        code: "custom",
        path: ["salaryMax"],
        message: "The maximum cannot be less than the minimum",
      });
    }
    if (v.expMin && v.expMax && months(v.expMax) < months(v.expMin)) {
      ctx.addIssue({
        code: "custom",
        path: ["expMax"],
        message: "The maximum cannot be less than the minimum",
      });
    }
  });

export function toDetailsForm(job: JobDetail): DetailsFormValues {
  return {
    title: job.title,
    slug: job.slug,
    requisitionId: job.requisition?.id ?? "",
    locationIds: job.locations.map((l) => l.id),
    employmentTypeId: job.employmentType?.id ?? "",
    expMin: job.expMin,
    expMax: job.expMax,
    openings: String(job.openings),
    salaryMin: job.salaryMin,
    salaryMax: job.salaryMax,
    showSalary: job.showSalary,
    description: job.description,
    responsibilities: job.responsibilities,
    requirements: job.requirements,
    skills: job.skills,
    hiringManagerId: job.hiringManager?.id ?? "",
    recruiterIds: job.recruiters.map((r) => r.id),
    closingDate: job.closingDate ?? "",
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Only the fields that differ from `base`, in wire form. */
export function detailsPatch(values: DetailsFormValues, base: DetailsFormValues): JobDetailsChange {
  const patch: JobDetailsChange = {};
  if (values.title.trim() !== base.title.trim()) patch.title = values.title.trim();
  if (values.slug.trim() !== base.slug.trim() && values.slug.trim() !== "") patch.slug = values.slug.trim();
  if (values.requisitionId !== base.requisitionId && values.requisitionId !== "") {
    patch.requisitionId = values.requisitionId;
  }
  if (!same(values.locationIds, base.locationIds)) patch.locationIds = values.locationIds;
  if (values.employmentTypeId !== base.employmentTypeId) {
    patch.employmentTypeId = values.employmentTypeId || null;
  }
  if (!same(values.expMin, base.expMin)) patch.expMin = values.expMin ?? { years: 0, months: 0 };
  if (!same(values.expMax, base.expMax)) patch.expMax = values.expMax;
  if (values.openings.trim() !== base.openings.trim() && /^\d+$/.test(values.openings.trim())) {
    patch.openings = Number(values.openings.trim());
  }
  if (values.salaryMin !== base.salaryMin) patch.salaryMin = values.salaryMin;
  if (values.salaryMax !== base.salaryMax) patch.salaryMax = values.salaryMax;
  if (values.showSalary !== base.showSalary) patch.showSalary = values.showSalary;
  // Sanitised HTML: compared in its canonical form, so opening a post, or the server rewriting the
  // markup it stored, never counts as an edit (and never sends a gated post back to review).
  if (normaliseHtml(values.description) !== normaliseHtml(base.description)) {
    patch.description = values.description;
  }
  if (normaliseHtml(values.responsibilities) !== normaliseHtml(base.responsibilities)) {
    patch.responsibilities = values.responsibilities;
  }
  if (normaliseHtml(values.requirements) !== normaliseHtml(base.requirements)) {
    patch.requirements = values.requirements;
  }
  if (!same(values.skills, base.skills)) patch.skills = values.skills;
  if (values.hiringManagerId !== base.hiringManagerId) {
    patch.hiringManagerId = values.hiringManagerId || null;
  }
  if (!same(values.recruiterIds, base.recruiterIds)) patch.recruiterIds = values.recruiterIds;
  if (values.closingDate !== base.closingDate) patch.closingDate = values.closingDate || null;
  return patch;
}

export function reReviewKeysIn(patch: object): string[] {
  const keys = Object.keys(patch);
  const labels = RE_REVIEW_KEYS.filter((k) => keys.includes(k)).map((k) => RE_REVIEW_LABELS[k]);
  return [...new Set(labels)];
}

/**
 * Labels of the review-gated fields (title, description, salary...) that differ from `base`: what a
 * non-draft post will not autosave. Empty when nothing gated changed. This is the one place that
 * decides "gated edit"; the builder's leave-tab prompt and the details section both use it.
 */
export function gatedChanges(values: DetailsFormValues, base: DetailsFormValues): string[] {
  return reReviewKeysIn(detailsPatch(values, base));
}

// --- panel -------------------------------------------------------------------------------

export interface PanelFormValues {
  panelIds: string[];
  scoreMax: string;
  rounds: Array<{ name: string }>;
}

export const panelSchema = z.object({
  panelIds: z.array(z.string()).min(MIN_PANEL, "Choose at least two people for the panel"),
  scoreMax: z
    .string()
    .trim()
    .refine((v) => /^\d+(\.\d)?$/.test(v) && Number(v) > 0 && Number(v) <= 1000, {
      message: "Enter a number above 0 and up to 1,000, with at most one decimal",
    }),
  rounds: z
    .array(
      z.object({
        name: z
          .string()
          .trim()
          .min(1, "Name every round")
          .max(MAX_ROUND_NAME, `Use ${MAX_ROUND_NAME} characters or fewer`),
      }),
    )
    .min(1, "Keep at least one round")
    .max(MAX_ROUNDS, `Keep at most ${MAX_ROUNDS} rounds`)
    .superRefine((rounds, ctx) => {
      const seen = new Set<string>();
      rounds.forEach((r, i) => {
        const key = r.name.trim().toLowerCase();
        if (key && seen.has(key)) {
          ctx.addIssue({ code: "custom", path: [i, "name"], message: "Round names must be different" });
        }
        seen.add(key);
      });
    }),
});

export function toPanelForm(job: JobDetail): PanelFormValues {
  return {
    panelIds: job.panel.map((p) => p.id),
    scoreMax: String(job.scoreMax),
    rounds: job.rounds.map((r: JobRound) => ({ name: r.name })),
  };
}

export function panelPayload(values: PanelFormValues) {
  return {
    panelIds: values.panelIds,
    scoreMax: Number(values.scoreMax.trim()),
    rounds: values.rounds.map((r, i) => ({ no: i + 1, name: r.name.trim() })),
  };
}

// --- settings ----------------------------------------------------------------------------

export interface SettingsFormValues {
  defaultSenderId: string;
  visibility: JobVisibility;
  oneApplicationPerEmail: boolean;
  confirmationMessage: string;
}

export const settingsSchema = z.object({
  defaultSenderId: z.string(),
  visibility: z.enum(["public", "link_only", "internal"]),
  oneApplicationPerEmail: z.boolean(),
  confirmationMessage: z
    .string()
    .max(MAX_CONFIRMATION, `Keep the message under ${MAX_CONFIRMATION.toLocaleString("en-IN")} characters`),
});

export function toSettingsForm(job: JobDetail): SettingsFormValues {
  return {
    defaultSenderId: job.defaultSenderId ?? "",
    visibility: job.visibility,
    oneApplicationPerEmail: job.oneApplicationPerEmail,
    confirmationMessage: job.confirmationMessage,
  };
}

export function settingsPatch(values: SettingsFormValues, base: SettingsFormValues): JobSettingsChange {
  const patch: JobSettingsChange = {};
  if (values.defaultSenderId !== base.defaultSenderId) patch.defaultSenderId = values.defaultSenderId || null;
  if (values.visibility !== base.visibility) patch.visibility = values.visibility;
  if (values.oneApplicationPerEmail !== base.oneApplicationPerEmail) {
    patch.oneApplicationPerEmail = values.oneApplicationPerEmail;
  }
  if (values.confirmationMessage.trim() !== base.confirmationMessage.trim()) {
    patch.confirmationMessage = values.confirmationMessage;
  }
  return patch;
}

// --- readiness wording (shared by the review bar and the not-ready dialog) -----------------

export const READINESS_LABEL: Record<string, string> = {
  PANEL_MISSING: "A panel of at least two people",
  MAX_MARKS_MISSING: "Maximum marks for the test",
  CHECKLIST_MISSING: "A document checklist",
  CHECKLIST_INVALID: "A document checklist without problems",
  OFFER_TEMPLATE_MISSING: "An offer letter template",
  requisition: "An approved requisition",
  description: "A job description",
};

export const READINESS_TAB: Record<string, string> = {
  PANEL_MISSING: "panel",
  MAX_MARKS_MISSING: "test-set",
  CHECKLIST_MISSING: "documents",
  CHECKLIST_INVALID: "documents",
  OFFER_TEMPLATE_MISSING: "offer-settings",
  requisition: "details",
  description: "details",
};
