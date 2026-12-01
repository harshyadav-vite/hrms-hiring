// Pure, immutable edits of a FormSchema. The store wraps these with history and onChange; keeping them
// pure makes the locked-block rules easy to test. Every function either returns a new schema or refuses
// with a plain-English reason (never throws for a user action).
import type {
  Condition,
  ConditionGroup,
  FormSchema,
  Option,
  Question,
  QuestionType,
  Section,
} from "../schema";
import { DEFAULT_SECTION_ID, makeQuestion, makeSection } from "./defaults";
import { isValidId, newId } from "./ids";
import { convertQuestion, typesFor, type FormKind } from "./rules";

export type Result<T extends object = object> =
  | ({ ok: true; schema: FormSchema } & T)
  | { ok: false; reason: string };

const refuse = (reason: string): { ok: false; reason: string } => ({ ok: false, reason });

export function isLockedQuestion(q: Question): boolean {
  return q.locked === true || q.system !== undefined;
}

export function isLockedSection(schema: FormSchema, section: Section): boolean {
  return schema.kind === "application" && section.id === DEFAULT_SECTION_ID;
}

export interface QuestionLocation {
  section: Section;
  sectionIndex: number;
  question: Question;
  index: number;
}

export function findQuestion(schema: FormSchema, id: string): QuestionLocation | null {
  for (let sectionIndex = 0; sectionIndex < schema.sections.length; sectionIndex++) {
    const section = schema.sections[sectionIndex];
    if (!section) continue;
    const index = section.items.findIndex((q) => q.id === id);
    const question = section.items[index];
    if (question) return { section, sectionIndex, question, index };
  }
  return null;
}

export function findSection(schema: FormSchema, id: string): { section: Section; index: number } | null {
  const index = schema.sections.findIndex((s) => s.id === id);
  const section = schema.sections[index];
  return section ? { section, index } : null;
}

export function allIds(schema: FormSchema): Set<string> {
  const ids = new Set<string>();
  for (const s of schema.sections) {
    ids.add(s.id);
    for (const q of s.items) {
      ids.add(q.id);
      for (const o of q.options ?? []) ids.add(o.id);
    }
  }
  return ids;
}

/** Questions in form order (section by section). */
export function flatQuestions(schema: FormSchema): Question[] {
  return schema.sections.flatMap((s) => s.items);
}

function mapSection(schema: FormSchema, id: string, fn: (s: Section) => Section): FormSchema {
  return { ...schema, sections: schema.sections.map((s) => (s.id === id ? fn(s) : s)) };
}

function mapQuestion(schema: FormSchema, id: string, fn: (q: Question) => Question): FormSchema {
  return {
    ...schema,
    sections: schema.sections.map((s) =>
      s.items.some((q) => q.id === id)
        ? { ...s, items: s.items.map((q) => (q.id === id ? fn(q) : q)) }
        : s,
    ),
  };
}

function moveInArray<T>(list: readonly T[], from: number, to: number): T[] {
  const copy = [...list];
  const [moved] = copy.splice(from, 1);
  if (moved === undefined) return copy;
  copy.splice(Math.max(0, Math.min(to, copy.length)), 0, moved);
  return copy;
}

// ---- sections -------------------------------------------------------------------------------------

export function addSection(schema: FormSchema, afterSectionId?: string): Result<{ section: Section }> {
  const section = makeSection();
  section.id = newId("s", allIds(schema));
  let at = schema.sections.length;
  if (afterSectionId) {
    const found = findSection(schema, afterSectionId);
    if (found) at = found.index + 1;
  }
  const sections = [...schema.sections];
  sections.splice(at, 0, section);
  return { ok: true, schema: { ...schema, sections }, section };
}

type OptionMap = Map<string, string>;
interface CloneMaps {
  questions: Map<string, string>;
  options: OptionMap;
}

function mapValue(value: Condition["value"], optionIds: OptionMap): Condition["value"] {
  if (typeof value === "string") return optionIds.get(value) ?? value;
  if (Array.isArray(value)) return value.map((v) => optionIds.get(v) ?? v);
  return value;
}

/** Copy of `q` with id `id`: fresh option ids (recorded in `maps`), knockout value re-pointed. */
function cloneQuestionWith(q: Question, id: string, taken: Set<string>, maps: CloneMaps): Question {
  const copy: Question = { ...q, id };
  delete copy.system;
  delete copy.locked;
  if (q.options) {
    copy.options = q.options.map((o) => {
      const oid = newId("o", taken);
      taken.add(oid);
      maps.options.set(o.id, oid);
      return { ...o, id: oid };
    });
  }
  if (q.validation) {
    copy.validation = {
      ...q.validation,
      ...(q.validation.accept ? { accept: [...q.validation.accept] } : {}),
    };
  }
  if (q.knockout) {
    copy.knockout = { ...q.knockout };
    if (q.knockout.value !== undefined) copy.knockout.value = mapValue(q.knockout.value, maps.options);
  }
  return copy;
}

function remapGroup(group: ConditionGroup | null | undefined, maps: CloneMaps): ConditionGroup | null | undefined {
  if (!group) return group;
  return {
    all: group.all.map((c) => {
      const questionId = maps.questions.get(c.questionId);
      if (questionId === undefined) return { ...c };
      const next: Condition = { ...c, questionId };
      if (c.value !== undefined) next.value = mapValue(c.value, maps.options);
      return next;
    }),
  };
}

/** Copy a section: new ids for the section, its questions and options; conditions inside it re-pointed. */
function cloneSection(source: Section, taken: Set<string>): Section {
  const maps: CloneMaps = { questions: new Map(), options: new Map() };
  const sectionId = newId("s", taken);
  taken.add(sectionId);
  const items = source.items.map((q) => {
    const id = newId("q", taken);
    taken.add(id);
    maps.questions.set(q.id, id);
    return cloneQuestionWith(q, id, taken, maps);
  });
  // second pass: a condition can point at an earlier question of the same section
  const rebuilt = items.map((copy, i) => {
    const original = source.items[i];
    if (original?.conditions === undefined) return copy;
    return { ...copy, conditions: remapGroup(original.conditions, maps) ?? null };
  });
  const out: Section = { ...source, id: sectionId, items: rebuilt };
  if (source.title) out.title = `${source.title} (copy)`;
  if (source.conditions !== undefined) out.conditions = remapGroup(source.conditions, maps) ?? null;
  return out;
}

export function duplicateSection(schema: FormSchema, id: string): Result<{ section: Section }> {
  const found = findSection(schema, id);
  if (!found) return refuse("That section no longer exists.");
  if (isLockedSection(schema, found.section)) return refuse("The default block cannot be duplicated.");
  const section = cloneSection(found.section, allIds(schema));
  const sections = [...schema.sections];
  sections.splice(found.index + 1, 0, section);
  return { ok: true, schema: { ...schema, sections }, section };
}

export interface DeletedSection {
  kind: "section";
  section: Section;
  index: number;
}
export interface DeletedQuestion {
  kind: "question";
  question: Question;
  sectionId: string;
  index: number;
}
export type DeletedRecord = DeletedSection | DeletedQuestion;

export function deleteSection(schema: FormSchema, id: string): Result<{ deleted: DeletedSection }> {
  const found = findSection(schema, id);
  if (!found) return refuse("That section no longer exists.");
  if (isLockedSection(schema, found.section)) return refuse("The default block cannot be deleted.");
  return {
    ok: true,
    schema: { ...schema, sections: schema.sections.filter((s) => s.id !== id) },
    deleted: { kind: "section", section: found.section, index: found.index },
  };
}

/** Lowest index a movable section may take (the locked default block always stays first). */
function firstMovableIndex(schema: FormSchema): number {
  const first = schema.sections[0];
  return first && isLockedSection(schema, first) ? 1 : 0;
}

export function moveSection(schema: FormSchema, id: string, toIndex: number): Result {
  const found = findSection(schema, id);
  if (!found) return refuse("That section no longer exists.");
  if (isLockedSection(schema, found.section)) return refuse("The default block cannot be moved.");
  const target = Math.max(firstMovableIndex(schema), Math.min(toIndex, schema.sections.length - 1));
  if (target === found.index) return { ok: true, schema };
  return { ok: true, schema: { ...schema, sections: moveInArray(schema.sections, found.index, target) } };
}

export function updateSection(
  schema: FormSchema,
  id: string,
  patch: Partial<Pick<Section, "title" | "description" | "conditions">>,
): Result {
  const found = findSection(schema, id);
  if (!found) return refuse("That section no longer exists.");
  if (isLockedSection(schema, found.section)) return refuse("The default block cannot be edited.");
  return {
    ok: true,
    schema: mapSection(schema, id, (s) => {
      const next: Section = { ...s, ...patch };
      if (next.description === "") delete next.description;
      if (next.conditions && next.conditions.all.length === 0) next.conditions = null;
      return next;
    }),
  };
}

// ---- questions ------------------------------------------------------------------------------------

export function addQuestion(
  schema: FormSchema,
  sectionId: string,
  type: QuestionType = "short_text",
  atIndex?: number,
): Result<{ question: Question }> {
  const found = findSection(schema, sectionId);
  if (!found) return refuse("That section no longer exists.");
  if (isLockedSection(schema, found.section)) return refuse("The default block always has the same five questions.");
  if (!typesFor(schema.kind).includes(type)) return refuse("That question type is not available here.");
  const taken = allIds(schema);
  const question = makeQuestion(type);
  question.id = newId("q", taken);
  taken.add(question.id);
  for (const o of question.options ?? []) o.id = newId("o", taken);
  const items = [...found.section.items];
  items.splice(atIndex === undefined ? items.length : Math.max(0, Math.min(atIndex, items.length)), 0, question);
  return { ok: true, schema: mapSection(schema, sectionId, (s) => ({ ...s, items })), question };
}

export function duplicateQuestion(schema: FormSchema, id: string): Result<{ question: Question }> {
  const found = findQuestion(schema, id);
  if (!found) return refuse("That question no longer exists.");
  if (isLockedQuestion(found.question)) return refuse("Questions in the default block cannot be duplicated.");
  const taken = allIds(schema);
  const copyId = newId("q", taken);
  taken.add(copyId);
  const question = cloneQuestionWith(found.question, copyId, taken, { questions: new Map(), options: new Map() });
  if (found.question.conditions !== undefined) question.conditions = found.question.conditions;
  if (question.label) question.label = `${question.label} (copy)`;
  const items = [...found.section.items];
  items.splice(found.index + 1, 0, question);
  return { ok: true, schema: mapSection(schema, found.section.id, (s) => ({ ...s, items })), question };
}

export function deleteQuestion(schema: FormSchema, id: string): Result<{ deleted: DeletedQuestion }> {
  const found = findQuestion(schema, id);
  if (!found) return refuse("That question no longer exists.");
  if (isLockedQuestion(found.question)) return refuse("Questions in the default block cannot be deleted.");
  return {
    ok: true,
    schema: mapSection(schema, found.section.id, (s) => ({ ...s, items: s.items.filter((q) => q.id !== id) })),
    deleted: { kind: "question", question: found.question, sectionId: found.section.id, index: found.index },
  };
}

/** Put a deleted section or question back where it was (or as near as the form now allows). */
export function restoreDeleted(schema: FormSchema, record: DeletedRecord): Result {
  const taken = allIds(schema);
  if (record.kind === "section") {
    if (taken.has(record.section.id)) return refuse("That section is already back.");
    const sections = [...schema.sections];
    const at = Math.max(firstMovableIndex(schema), Math.min(record.index, sections.length));
    sections.splice(at, 0, record.section);
    return { ok: true, schema: { ...schema, sections } };
  }
  if (taken.has(record.question.id)) return refuse("That question is already back.");
  const target =
    findSection(schema, record.sectionId)?.section ??
    [...schema.sections].reverse().find((s) => !isLockedSection(schema, s));
  if (!target || isLockedSection(schema, target)) return refuse("There is no section to put it back in.");
  const items = [...target.items];
  items.splice(Math.max(0, Math.min(record.index, items.length)), 0, record.question);
  return { ok: true, schema: mapSection(schema, target.id, (s) => ({ ...s, items })) };
}

/** Move within a section or across sections. `toIndex` is the position in the target section's list. */
export function moveQuestion(schema: FormSchema, id: string, toSectionId: string, toIndex: number): Result {
  const found = findQuestion(schema, id);
  if (!found) return refuse("That question no longer exists.");
  if (isLockedQuestion(found.question)) return refuse("Questions in the default block cannot be moved.");
  const target = findSection(schema, toSectionId);
  if (!target) return refuse("That section no longer exists.");
  if (isLockedSection(schema, target.section)) return refuse("Nothing can be moved into the default block.");
  if (target.section.id === found.section.id) {
    const to = Math.max(0, Math.min(toIndex, found.section.items.length - 1));
    if (to === found.index) return { ok: true, schema };
    return {
      ok: true,
      schema: mapSection(schema, found.section.id, (s) => ({ ...s, items: moveInArray(s.items, found.index, to) })),
    };
  }
  return {
    ok: true,
    schema: {
      ...schema,
      sections: schema.sections.map((s) => {
        if (s.id === found.section.id) return { ...s, items: s.items.filter((q) => q.id !== id) };
        if (s.id === target.section.id) {
          const items = [...s.items];
          items.splice(Math.max(0, Math.min(toIndex, items.length)), 0, found.question);
          return { ...s, items };
        }
        return s;
      }),
    },
  };
}

/** Patch of the fields a user edits; type changes go through `changeQuestionType`. */
export type QuestionPatch = Partial<
  Pick<Question, "label" | "help" | "required" | "options" | "allowOther" | "validation" | "conditions" | "knockout" | "pii">
>;

const DECLARATION_ALLOWED: ReadonlyArray<keyof QuestionPatch> = ["label"];

export function updateQuestion(schema: FormSchema, id: string, patch: QuestionPatch): Result {
  const found = findQuestion(schema, id);
  if (!found) return refuse("That question no longer exists.");
  if (isLockedQuestion(found.question)) {
    const keys = Object.keys(patch) as Array<keyof QuestionPatch>;
    const allowed = found.question.system === "declaration" ? DECLARATION_ALLOWED : [];
    if (keys.some((k) => !allowed.includes(k))) {
      return refuse(
        found.question.system === "declaration"
          ? "Only the wording of the declaration can be changed."
          : "Questions in the default block cannot be edited.",
      );
    }
  }
  return {
    ok: true,
    schema: mapQuestion(schema, id, (q) => {
      const next: Question = { ...q, ...patch };
      if (next.help === "" || next.help === undefined) delete next.help;
      if (next.type === "compensation") next.pii = "sensitive_pii";
      if (next.conditions && next.conditions.all.length === 0) next.conditions = null;
      if (next.validation && Object.keys(next.validation).length === 0) delete next.validation;
      return next;
    }),
  };
}

export function changeQuestionType(schema: FormSchema, id: string, type: QuestionType): Result<{ lost: string[] }> {
  const found = findQuestion(schema, id);
  if (!found) return refuse("That question no longer exists.");
  if (isLockedQuestion(found.question)) return refuse("Questions in the default block cannot change type.");
  if (!typesFor(schema.kind).includes(type)) return refuse("That question type is not available here.");
  const { question, lost } = convertQuestion(found.question, type);
  const taken = allIds(schema);
  if (OPTION_TYPES_NEEDING_SEED.has(type) && (!question.options || question.options.length === 0)) {
    question.options = [{ id: newId("o", taken), label: "" }];
  }
  return { ok: true, schema: mapQuestion(schema, id, () => question), lost };
}

const OPTION_TYPES_NEEDING_SEED: ReadonlySet<QuestionType> = new Set(["multiple_choice", "checkboxes", "dropdown"]);

// ---- options --------------------------------------------------------------------------------------

export function addOption(schema: FormSchema, questionId: string, label = ""): Result<{ option: Option }> {
  const found = findQuestion(schema, questionId);
  if (!found) return refuse("That question no longer exists.");
  const option: Option = { id: newId("o", allIds(schema)), label };
  return updateWith(schema, questionId, { options: [...(found.question.options ?? []), option] }, { option });
}

export function updateOption(schema: FormSchema, questionId: string, optionId: string, label: string): Result {
  const found = findQuestion(schema, questionId);
  if (!found) return refuse("That question no longer exists.");
  return updateQuestion(schema, questionId, {
    options: (found.question.options ?? []).map((o) => (o.id === optionId ? { ...o, label } : o)),
  });
}

export function removeOption(schema: FormSchema, questionId: string, optionId: string): Result {
  const found = findQuestion(schema, questionId);
  if (!found) return refuse("That question no longer exists.");
  return updateQuestion(schema, questionId, {
    options: (found.question.options ?? []).filter((o) => o.id !== optionId),
  });
}

export function moveOption(schema: FormSchema, questionId: string, from: number, to: number): Result {
  const found = findQuestion(schema, questionId);
  if (!found) return refuse("That question no longer exists.");
  const options = found.question.options ?? [];
  if (from < 0 || from >= options.length) return { ok: true, schema };
  return updateQuestion(schema, questionId, { options: moveInArray(options, from, to) });
}

function updateWith<T extends object>(schema: FormSchema, id: string, patch: QuestionPatch, extra: T): Result<T> {
  const res = updateQuestion(schema, id, patch);
  return res.ok ? { ...res, ...extra } : res;
}

// ---- whole-form ----------------------------------------------------------------------------------

export function setLayout(schema: FormSchema, layout: FormSchema["settings"]["layout"]): FormSchema {
  return schema.settings.layout === layout ? schema : { ...schema, settings: { ...schema.settings, layout } };
}

/**
 * Re-id any imported section/question/option whose id is malformed or already used, re-pointing the
 * conditions that referred to them. Imported sections therefore always join the form safely.
 */
export function adoptSections(
  schema: FormSchema,
  incoming: Section[],
): { sections: Section[]; skipped: number } {
  const taken = allIds(schema);
  const allowed = new Set(typesFor(schema.kind));
  const map = new Map<string, string>();
  let skipped = 0;
  const claim = (id: string, prefix: "s" | "q" | "o"): string => {
    const fresh = isValidId(id) && id.startsWith(prefix) && !taken.has(id) ? id : newId(prefix, taken);
    taken.add(fresh);
    if (fresh !== id) map.set(id, fresh);
    return fresh;
  };
  const sections: Section[] = [];
  for (const s of incoming) {
    const sectionId = claim(s.id, "s");
    const items: Question[] = [];
    for (const q of s.items) {
      if (!allowed.has(q.type)) {
        skipped++;
        continue;
      }
      const id = claim(q.id, "q");
      const copy: Question = { ...q, id };
      delete copy.system;
      delete copy.locked;
      if (copy.type === "compensation") copy.pii = "sensitive_pii";
      if (q.options) copy.options = q.options.map((o) => ({ ...o, id: claim(o.id, "o") }));
      items.push(copy);
    }
    sections.push({ ...s, id: sectionId, items });
  }
  const remap = (g: ConditionGroup | null | undefined): ConditionGroup | null | undefined =>
    g ? { all: g.all.map((c: Condition) => ({ ...c, questionId: map.get(c.questionId) ?? c.questionId })) } : g;
  return {
    skipped,
    sections: sections.map((s) => ({
      ...s,
      ...(s.conditions !== undefined ? { conditions: remap(s.conditions) ?? null } : {}),
      items: s.items.map((q) => (q.conditions !== undefined ? { ...q, conditions: remap(q.conditions) ?? null } : q)),
    })),
  };
}

export function appendSections(schema: FormSchema, incoming: Section[]): Result<{ added: number; skipped: number }> {
  const { sections, skipped } = adoptSections(schema, incoming);
  const added = sections.reduce((n, s) => n + s.items.length, 0);
  return { ok: true, schema: { ...schema, sections: [...schema.sections, ...sections] }, added, skipped };
}

export type { FormKind };
