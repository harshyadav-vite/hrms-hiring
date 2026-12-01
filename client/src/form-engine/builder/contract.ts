// Structural rules of CONTRACTS section 7 that every schema the builder produces must satisfy. This is a
// test-side checker for the builder's own output; the host runs U07's `validateSchema` for the full set.
import type { FormSchema, Question } from "../schema";
import { DEFAULT_SECTION_ID, SYSTEM_IDS } from "./defaults";
import { ID_PATTERN } from "./ids";
import { canKnockout, CHECKLIST_TYPES, APPLICATION_TYPES, OPTION_TYPES } from "./rules";

export function structuralErrors(schema: FormSchema): string[] {
  const errors: string[] = [];
  const err = (m: string) => errors.push(m);
  if (schema.schemaVersion !== 1) err("schemaVersion must be 1");
  if (schema.kind !== "application" && schema.kind !== "checklist") err("bad kind");
  if (schema.settings.layout !== "single" && schema.settings.layout !== "stepper") err("bad layout");

  const seen = new Set<string>();
  const unique = (id: string) => {
    if (seen.has(id)) err(`duplicate id ${id}`);
    seen.add(id);
  };
  const position = new Map<string, number>();
  let n = 0;
  for (const s of schema.sections) for (const q of s.items) position.set(q.id, n++);

  if (schema.kind === "application") {
    const first = schema.sections[0];
    if (first?.id !== DEFAULT_SECTION_ID) err("first section must be sdefault");
    const expected = [SYSTEM_IDS.full_name, SYSTEM_IDS.email, SYSTEM_IDS.phone, SYSTEM_IDS.resume, SYSTEM_IDS.declaration];
    if (JSON.stringify(first?.items.map((q) => q.id)) !== JSON.stringify(expected)) err("default block must hold the five system questions in order");
    for (const q of first?.items ?? []) if (!q.locked || !q.system) err(`${q.id} must be locked with a system field`);
    const resume = first?.items.find((q) => q.system === "resume");
    if (resume?.validation?.accept?.join() !== "pdf" || resume.validation.maxSizeMb !== 5 || resume.validation.maxFiles !== 1) err("resume must accept pdf only, 5 MB, 1 file");
    const decl = first?.items.find((q) => q.system === "declaration");
    if (decl?.type !== "yes_no" || decl.validation?.mustBeTrue !== true) err("declaration must be yes_no with mustBeTrue");
    const email = first?.items.find((q) => q.system === "email");
    if (email?.validation?.format !== "email") err("email must have format email");
  } else if (schema.sections.some((s) => s.id === DEFAULT_SECTION_ID)) {
    err("a checklist has no default block");
  }

  const allowed = new Set<string>(schema.kind === "checklist" ? CHECKLIST_TYPES : APPLICATION_TYPES);
  schema.sections.forEach((s, si) => {
    unique(s.id);
    if (!ID_PATTERN.test(s.id) || !s.id.startsWith("s")) err(`bad section id ${s.id}`);
    if (s.title.trim() === "") err(`section ${s.id} has no title`);
    const start = [...schema.sections.slice(0, si)].reduce((a, x) => a + x.items.length, 0);
    for (const c of s.conditions?.all ?? []) {
      const p = position.get(c.questionId);
      if (p === undefined || p >= start) err(`section ${s.id} condition must reference an earlier question`);
    }
    for (const q of s.items) checkQuestion(q);
  });

  function checkQuestion(q: Question) {
    unique(q.id);
    if (!ID_PATTERN.test(q.id) || !q.id.startsWith("q")) err(`bad question id ${q.id}`);
    if (q.label.trim() === "") err(`question ${q.id} has no label`);
    if (!allowed.has(q.type)) err(`${q.id}: type ${q.type} not allowed in ${schema.kind}`);
    if (q.type === "compensation" && q.pii !== "sensitive_pii") err(`${q.id}: compensation must be sensitive_pii`);
    if (OPTION_TYPES.has(q.type)) {
      if (!q.options || q.options.length === 0) err(`${q.id}: needs options`);
      for (const o of q.options ?? []) {
        unique(o.id);
        if (!ID_PATTERN.test(o.id) || !o.id.startsWith("o")) err(`bad option id ${o.id}`);
        if (o.label.trim() === "") err(`${q.id}: blank option`);
      }
    } else if (q.options) err(`${q.id}: options on a non-choice type`);
    if (q.allowOther && q.type !== "multiple_choice") err(`${q.id}: allowOther only for multiple choice`);
    if (q.type === "file") {
      const v = q.validation;
      if (!v?.accept || v.accept.length === 0) err(`${q.id}: file needs accept`);
      if ((v?.maxSizeMb ?? 5) > 10 || (v?.maxSizeMb ?? 5) < 1) err(`${q.id}: maxSizeMb must be 1 to 10`);
    }
    if (q.type === "paragraph" && (q.validation?.maxLength ?? 2000) > 100000) err(`${q.id}: paragraph max too large`);
    if (q.knockout && !canKnockout(q.type)) err(`${q.id}: knockout not allowed on ${q.type}`);
    if (q.knockout && q.knockout.label.trim() === "") err(`${q.id}: knockout needs a label`);
    for (const c of q.conditions?.all ?? []) {
      const p = position.get(c.questionId);
      if (p === undefined || p >= (position.get(q.id) ?? 0)) err(`${q.id}: condition must reference an earlier question`);
    }
    if (schema.kind === "checklist" && (q.conditions || q.knockout)) err(`${q.id}: no logic in a checklist`);
  }
  return errors;
}
