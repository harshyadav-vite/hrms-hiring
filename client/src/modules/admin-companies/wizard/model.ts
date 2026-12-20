import { z } from "zod";
import type {
  BrandTokenSet,
  CopyMode,
  CreateCompanyInput,
  MasterMode,
} from "@/api/hooks/adminCompanies";
import { checkDomains, checkOrigins, parseLines } from "@/modules/company-setup/schemas";

export const STEP_TITLES = [
  "Company details",
  "Email and website",
  "Starting masters",
  "First people",
] as const;
export const LAST_STEP = STEP_TITLES.length - 1;

/** The look a company gets when no source company is chosen (AS-17, same as the server default). */
export const DEFAULT_LOOK: Required<Pick<BrandTokenSet, "primary" | "accent">> = {
  primary: "#1B2A4A",
  accent: "#E8692E",
};

export const DEFAULT_DECLARATION =
  "I declare that the information I have given in this application is true and complete to the best of my knowledge.";

const hex = z
  .string()
  .trim()
  .regex(/^#[0-9A-Fa-f]{6}$/, "Use six digits, for example #1B2A4A");

/** Same rules as the server (`apps/companies/validators.py`); the server stays authoritative. */
export const SLUG_PATTERN = /^[a-z][a-z0-9-]{0,47}[a-z0-9]$/;
export const CODE_PATTERN = /^[A-Za-z][A-Za-z0-9]{1,15}$/;

export const detailsSchema = z.object({
  name: z.string().trim().min(2, "Enter the company name").max(200, "Use at most 200 characters"),
  legalName: z.string().trim().max(300, "Use at most 300 characters"),
  code: z
    .string()
    .trim()
    .regex(
      CODE_PATTERN,
      "Use 2 to 16 letters or digits, starting with a letter, for example NEWCO",
    ),
  slug: z
    .string()
    .trim()
    .toLowerCase()
    .regex(
      SLUG_PATTERN,
      "Use 2 to 49 lower-case letters, digits or hyphens, starting with a letter and not ending with a hyphen, for example newco",
    ),
  address: z.string().trim().max(1000, "Use at most 1000 characters"),
  declarationText: z
    .string()
    .trim()
    .min(10, "Write the declaration candidates will tick")
    .max(1000, "Use at most 1000 characters"),
});

export const emailSchema = z.object({
  domains: z
    .string()
    .max(4000, "Use at most 4000 characters")
    .superRefine((text, ctx) => {
      const problem = checkDomains(text);
      if (problem) ctx.addIssue({ code: "custom", message: problem });
      else if (parseLines(text).length > 20)
        ctx.addIssue({ code: "custom", message: "Add at most 20 domains." });
    }),
  origins: z
    .string()
    .max(8000, "Use at most 8000 characters")
    .superRefine((text, ctx) => {
      const problem = checkOrigins(text);
      if (problem) ctx.addIssue({ code: "custom", message: problem });
      else if (parseLines(text).length > 50)
        ctx.addIssue({ code: "custom", message: "Add at most 50 origins." });
    }),
  brandingSource: z.string(),
  primary: hex,
  accent: hex,
});

export const wizardSchema = detailsSchema.extend(emailSchema.shape);
export type WizardValues = z.infer<typeof wizardSchema>;

export const STEP_FIELDS: ReadonlyArray<ReadonlyArray<keyof WizardValues>> = [
  ["name", "legalName", "code", "slug", "address", "declarationText"],
  ["domains", "origins", "brandingSource", "primary", "accent"],
  [],
  [],
];

export const EMPTY_VALUES: WizardValues = {
  name: "",
  legalName: "",
  code: "",
  slug: "",
  address: "",
  declarationText: DEFAULT_DECLARATION,
  domains: "",
  origins: "",
  brandingSource: "",
  primary: DEFAULT_LOOK.primary,
  accent: DEFAULT_LOOK.accent,
};

const LEGAL_SUFFIX = /\b(pvt|private|ltd|limited|llp|inc|co|company)\b\.?/g;

/** "Newco Pvt. Ltd." -> "newco": a suggestion only; the admin can type any valid web address. */
export function slugify(name: string): string {
  const words = name
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, " ")
    .replace(LEGAL_SUFFIX, " ");
  const base = words
    .trim()
    .replace(/\s+/g, "-")
    .replace(/^[^a-z]+/, "");
  return base.slice(0, 49).replace(/-+$/, "");
}

/** `https://newco.in` and `https://www.newco.in` for each domain. */
export function originsFromDomains(domains: string): string {
  const origins: string[] = [];
  for (const domain of parseLines(domains).map((d) => d.toLowerCase())) {
    origins.push(`https://${domain}`);
    if (!domain.startsWith("www.")) origins.push(`https://www.${domain}`);
  }
  return origins.join("\n");
}

// ---- masters, stages, templates ----

export interface MasterRowDef {
  kind: string;
  title: string;
  /** Has a built-in standard set on the server (`standard_kinds`). */
  standard: boolean;
  /** What the server does when the kind is not mentioned. */
  defaultMode: MasterMode;
}

/** Every master kind of `KINDS` (server `apps/masters/kinds.py`), in the order the screens list them. */
export const MASTER_ROWS: readonly MasterRowDef[] = [
  { kind: "departments", title: "Departments", standard: false, defaultMode: "empty" },
  { kind: "locations", title: "Locations (with addresses)", standard: false, defaultMode: "empty" },
  { kind: "employment-types", title: "Employment types", standard: true, defaultMode: "standard" },
  {
    kind: "rejection-reasons",
    title: "Rejection reasons",
    standard: true,
    defaultMode: "standard",
  },
  { kind: "skills", title: "Skills", standard: false, defaultMode: "empty" },
  { kind: "qualifications", title: "Qualifications", standard: true, defaultMode: "empty" },
  {
    kind: "answer-lists",
    title: "Answer lists (with their items)",
    standard: false,
    defaultMode: "empty",
  },
  { kind: "reasons", title: "Reason lists", standard: true, defaultMode: "empty" },
  { kind: "signatories", title: "Signatories", standard: false, defaultMode: "empty" },
];

export interface MasterChoice {
  mode: MasterMode;
  source: string;
}

export type MasterChoices = Record<string, MasterChoice>;

export function initialMasterChoices(): MasterChoices {
  return Object.fromEntries(
    MASTER_ROWS.map((r) => [r.kind, { mode: r.defaultMode, source: "" } as MasterChoice]),
  );
}

export interface CopyChoice {
  /** Copy from another company when true; otherwise fresh defaults (stages: none). */
  copy: boolean;
  source: string;
}

export interface TemplateChoices {
  stages: CopyChoice;
  emailTemplates: CopyChoice;
  offerTemplates: CopyChoice;
}

export const initialTemplateChoices = (): TemplateChoices => ({
  stages: { copy: false, source: "" },
  emailTemplates: { copy: false, source: "" },
  offerTemplates: { copy: false, source: "" },
});

export interface PersonChoice {
  userId: string;
  fullName: string;
  email: string;
  roles: string[];
}

/** Problems with steps 3 and 4 (the form library only holds steps 1 and 2). Empty = fine. */
export function chooseProblems(
  masters: MasterChoices,
  templates: TemplateChoices,
  people: PersonChoice[],
  step: 2 | 3,
): string[] {
  const out: string[] = [];
  if (step === 2) {
    for (const row of MASTER_ROWS) {
      const c = masters[row.kind];
      if (c?.mode === "copy" && !c.source)
        out.push(`${row.title}: choose the company to copy from.`);
    }
    const labels: Record<keyof TemplateChoices, string> = {
      stages: "Pipeline stages",
      emailTemplates: "Email templates",
      offerTemplates: "Offer letter templates",
    };
    for (const key of Object.keys(labels) as Array<keyof TemplateChoices>) {
      if (templates[key].copy && !templates[key].source)
        out.push(`${labels[key]}: choose the company to copy from.`);
    }
  } else {
    people.forEach((p) => {
      if (p.roles.length === 0) out.push(`${p.fullName}: choose at least one role.`);
    });
  }
  return out;
}

/** The request body of `POST /admin/companies`. Only choices that differ from "nothing" are sent. */
export function buildPayload(
  values: WizardValues,
  masters: MasterChoices,
  templates: TemplateChoices,
  people: PersonChoice[],
): CreateCompanyInput {
  const v = wizardSchema.parse(values);
  const brandTokens: BrandTokenSet = {
    primary: v.primary.toUpperCase(),
    accent: v.accent.toUpperCase(),
  };
  const copyBlock = (c: CopyChoice, otherwise: CopyMode) => ({
    mode: c.copy ? ("copy" as const) : otherwise,
    ...(c.copy ? { source: c.source } : {}),
  });
  return {
    name: v.name,
    legalName: v.legalName,
    slug: v.slug,
    code: v.code.toUpperCase(),
    address: v.address,
    declarationText: v.declarationText,
    allowedEmailDomains: parseLines(v.domains).map((d) => d.toLowerCase()),
    allowedOrigins: parseLines(v.origins),
    branding: { ...(v.brandingSource ? { source: v.brandingSource } : {}), brandTokens },
    masters: MASTER_ROWS.map((row) => {
      const c = masters[row.kind] ?? { mode: row.defaultMode, source: "" };
      return {
        kind: row.kind,
        mode: c.mode,
        ...(c.mode === "copy" ? { source: c.source } : {}),
      };
    }),
    stages: copyBlock(templates.stages, "none") as CreateCompanyInput["stages"],
    emailTemplates: copyBlock(templates.emailTemplates, "standard"),
    offerTemplates: copyBlock(templates.offerTemplates, "standard"),
    members: people.map((p) => ({ userId: p.userId, roles: p.roles })),
  };
}

/** Which step a server error key belongs to (0-based). */
export function stepOfServerField(key: string): number {
  if (/^(name|legalName|slug|code|address|declarationText)$/.test(key)) return 0;
  if (/^(domains|origins|allowedEmailDomains|allowedOrigins|brand|branding)/i.test(key)) return 1;
  if (/^(masters|stages|emailTemplates|offerTemplates)/.test(key)) return 2;
  if (/^members/.test(key)) return 3;
  return 0;
}
