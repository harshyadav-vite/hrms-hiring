// Starting points: the default application block (F13, AS-05), an empty checklist, and new sections/questions.
import type { FormSchema, Question, QuestionType, Section } from "../schema";
import { newId } from "./ids";
import { defaultValidation, OPTION_TYPES, type FormKind } from "./rules";

export const DEFAULT_SECTION_ID = "sdefault";
export const SYSTEM_IDS = {
  full_name: "qfullname",
  email: "qemail",
  phone: "qphone",
  resume: "qresume",
  declaration: "qdeclaration",
} as const;

export const DEFAULT_DECLARATION =
  "The information I have given is true and complete to the best of my knowledge.";

/** The locked first section of every application form: name, email, phone, resume, declaration. */
export function defaultBlock(declarationText: string = DEFAULT_DECLARATION): Section {
  const items: Question[] = [
    {
      id: SYSTEM_IDS.full_name,
      type: "short_text",
      label: "Full name",
      required: true,
      system: "full_name",
      locked: true,
      pii: "pii",
    },
    {
      id: SYSTEM_IDS.email,
      type: "short_text",
      label: "Email",
      required: true,
      system: "email",
      locked: true,
      validation: { format: "email" },
      pii: "pii",
    },
    {
      id: SYSTEM_IDS.phone,
      type: "short_text",
      label: "Phone",
      required: true,
      system: "phone",
      locked: true,
      pii: "pii",
    },
    {
      id: SYSTEM_IDS.resume,
      type: "file",
      label: "Resume",
      required: true,
      system: "resume",
      locked: true,
      validation: { accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 },
      pii: "pii",
    },
    {
      id: SYSTEM_IDS.declaration,
      type: "yes_no",
      label: declarationText,
      required: true,
      system: "declaration",
      locked: true,
      validation: { mustBeTrue: true },
      pii: "none",
    },
  ];
  return { id: DEFAULT_SECTION_ID, title: "Your details", items };
}

export function defaultApplicationSchema(declarationText?: string): FormSchema {
  return {
    schemaVersion: 1,
    kind: "application",
    settings: { layout: "single" },
    sections: [defaultBlock(declarationText)],
  };
}

export function emptyChecklistSchema(): FormSchema {
  return { schemaVersion: 1, kind: "checklist", settings: { layout: "single" }, sections: [] };
}

export function emptySchema(kind: FormKind): FormSchema {
  return kind === "checklist" ? emptyChecklistSchema() : defaultApplicationSchema();
}

export function makeSection(): Section {
  return { id: newId("s"), title: "", items: [] };
}

/** A blank question of `type`, with the plan's defaults for that type. The label is left empty on purpose. */
export function makeQuestion(type: QuestionType = "short_text"): Question {
  const q: Question = {
    id: newId("q"),
    type,
    label: "",
    required: false,
    pii: type === "compensation" ? "sensitive_pii" : "none",
  };
  const validation = defaultValidation(type);
  if (validation) q.validation = validation;
  if (OPTION_TYPES.has(type)) q.options = [{ id: newId("o"), label: "" }];
  return q;
}

/**
 * Make `value` safe to edit: the right kind, the locked block in place (application), compensation
 * questions sensitive. Returns the same object when nothing needed fixing.
 */
export function normalizeSchema(value: FormSchema, kind: FormKind): FormSchema {
  let next = value;
  if (next.kind !== kind) next = { ...next, kind };
  if (kind === "application") {
    const first = next.sections[0];
    if (!first || first.id !== DEFAULT_SECTION_ID) {
      const rest = next.sections.filter((s) => s.id !== DEFAULT_SECTION_ID);
      next = { ...next, sections: [defaultBlock(), ...rest] };
    }
  }
  const fixPii = next.sections.some((s) =>
    s.items.some((q) => q.type === "compensation" && q.pii !== "sensitive_pii"),
  );
  if (fixPii) {
    next = {
      ...next,
      sections: next.sections.map((s) => ({
        ...s,
        items: s.items.map((q) =>
          q.type === "compensation" && q.pii !== "sensitive_pii"
            ? { ...q, pii: "sensitive_pii" as const }
            : q,
        ),
      })),
    };
  }
  return next;
}
