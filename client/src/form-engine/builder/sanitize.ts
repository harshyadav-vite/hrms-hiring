// Everything that comes into the builder from outside (a saved template, an Excel import) is rebuilt
// here before it touches the form: fresh or valid ids with conditions and knockout values re-pointed,
// unknown or forbidden types dropped, logic stripped in a checklist, validation clamped to the plan's
// limits, sizes bounded and strings trimmed. Nothing in the input is trusted to be well formed.
import { CONDITION_OPS } from "../engine/constants";
import type {
  Condition,
  ConditionGroup,
  ConditionOp,
  FileKind,
  FormSchema,
  KnockoutRule,
  Option,
  PiiClass,
  Question,
  QuestionType,
  Section,
  Validation,
} from "../schema";
import { patternProblem } from "../engine/pattern";
import { validateSchemaAs } from "../engine/validateSchema";
import { parseErrorPath } from "./check";
import { DEFAULT_SECTION_ID } from "./defaults";
import { isValidId, newId, type IdPrefix } from "./ids";
import {
  canKnockout,
  DEFAULT_FILE_MAX_MB,
  DEFAULT_MAX_FILES,
  defaultMaxLength,
  FILE_KINDS,
  LIMITS,
  MAX_FILE_MB,
  OPTION_TYPES,
  typesFor,
  VALIDATION_KEYS,
  type FormKind,
} from "./rules";

export interface Sanitized {
  sections: Section[];
  /** Questions dropped (type not allowed here, over the size limits). */
  skipped: number;
  /** Values that were shortened or clamped. */
  trimmed: number;
  /** Questions not added because the form's size caps (sections, questions) were reached. */
  limited: number;
}

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Rec) : null);
const OPS = new Set<string>(CONDITION_OPS);
const ALL_TYPES = new Set<string>([...typesFor("application"), ...typesFor("checklist")]);
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

class Counter {
  trimmed = 0;
  skipped = 0;
  limited = 0;
  str(v: unknown, max: number): string {
    if (typeof v !== "string") return "";
    if (v.length > max) {
      this.trimmed++;
      return v.slice(0, max);
    }
    return v;
  }
  int(v: unknown, min: number, max: number): number | undefined {
    if (typeof v !== "number" || !Number.isFinite(v)) return undefined;
    const n = Math.trunc(v);
    const c = Math.min(max, Math.max(min, n));
    if (c !== v) this.trimmed++;
    return c;
  }
  num(v: unknown): number | undefined {
    if (typeof v !== "number" || !Number.isFinite(v)) return undefined;
    const c = Math.min(LIMITS.numberAbs, Math.max(-LIMITS.numberAbs, v));
    if (c !== v) this.trimmed++;
    return c;
  }
}

export function sanitizeValidation(type: QuestionType, input: unknown, c: Counter = new Counter()): Validation | undefined {
  const v = rec(input) ?? {};
  const out: Validation = {};
  const owns = new Set<string>(VALIDATION_KEYS[type]);
  const put = <K extends keyof Validation>(key: K, value: Validation[K] | undefined) => {
    if (owns.has(key) && value !== undefined) out[key] = value;
  };
  put("minLength", c.int(v["minLength"], 0, LIMITS.textMaxLength));
  put("maxLength", c.int(v["maxLength"], 1, LIMITS.textMaxLength));
  if (typeof v["pattern"] === "string" && v["pattern"] !== "") {
    // the engine's own checker decides (dialect, length 200, quantifier and alternation caps)
    if (patternProblem(v["pattern"])) c.trimmed++;
    else {
      put("pattern", v["pattern"]);
      const m = c.str(v["patternMessage"], LIMITS.label);
      if (m) put("patternMessage", m);
    }
  }
  if (v["format"] === "email" || v["format"] === "url" || v["format"] === "number") put("format", v["format"]);
  put("minSelected", c.int(v["minSelected"], 0, LIMITS.selected));
  put("maxSelected", c.int(v["maxSelected"], 1, LIMITS.selected));
  put("min", c.num(v["min"]));
  put("max", c.num(v["max"]));
  put("decimals", c.int(v["decimals"], 0, LIMITS.decimals));
  if (typeof v["minDate"] === "string" && ISO_DATE.test(v["minDate"])) put("minDate", v["minDate"]);
  if (typeof v["maxDate"] === "string" && ISO_DATE.test(v["maxDate"])) put("maxDate", v["maxDate"]);
  if (type === "linear_scale") {
    put("scaleMax", v["scaleMax"] === 10 ? 10 : 5);
    const lo = c.str(v["minLabel"], LIMITS.label);
    const hi = c.str(v["maxLabel"], LIMITS.label);
    if (lo) put("minLabel", lo);
    if (hi) put("maxLabel", hi);
  }
  if (type === "file") {
    const accept = Array.isArray(v["accept"])
      ? FILE_KINDS.filter((k) => (v["accept"] as unknown[]).includes(k))
      : [];
    put("accept", (accept.length > 0 ? accept : ["pdf"]) as FileKind[]);
    put("maxSizeMb", c.int(v["maxSizeMb"], 1, MAX_FILE_MB) ?? DEFAULT_FILE_MAX_MB);
    put("maxFiles", c.int(v["maxFiles"], 1, LIMITS.maxFiles) ?? DEFAULT_MAX_FILES);
  }
  const hint = c.str(v["domainHint"], LIMITS.label);
  if (hint) put("domainHint", hint);
  put("minRows", c.int(v["minRows"], 0, LIMITS.maxRows));
  const dflt = defaultMaxLength(type);
  if (dflt !== undefined && out.maxLength === undefined) out.maxLength = dflt;
  return Object.keys(out).length > 0 ? out : undefined;
}

function sanitizeValue(v: unknown, c: Counter): Condition["value"] {
  if (typeof v === "string") return c.str(v, LIMITS.textValue);
  if (typeof v === "number") return c.num(v);
  if (typeof v === "boolean") return v;
  if (Array.isArray(v)) {
    const strings = v.filter((x): x is string => typeof x === "string");
    if (strings.length > LIMITS.inValues) c.trimmed++;
    return strings.slice(0, LIMITS.inValues).map((x) => c.str(x, LIMITS.textValue));
  }
  return undefined;
}

interface Maps {
  questions: Map<string, string>;
  /** old question id -> (old option id -> new option id) */
  options: Map<string, Map<string, string>>;
}

function remapValue(value: Condition["value"], optionMap: Map<string, string> | undefined): Condition["value"] {
  if (!optionMap) return value;
  if (typeof value === "string") return optionMap.get(value) ?? value;
  if (Array.isArray(value)) return value.map((x) => optionMap.get(x) ?? x);
  return value;
}

function sanitizeGroup(input: unknown, maps: Maps, c: Counter): ConditionGroup | null {
  const group = rec(input);
  const list = group && Array.isArray(group["all"]) ? (group["all"] as unknown[]) : [];
  const all: Condition[] = [];
  for (const raw of list.slice(0, LIMITS.conditions)) {
    const r = rec(raw);
    if (!r || typeof r["questionId"] !== "string" || typeof r["op"] !== "string" || !OPS.has(r["op"])) {
      c.trimmed++;
      continue;
    }
    const oldId = r["questionId"];
    const cond: Condition = { questionId: maps.questions.get(oldId) ?? oldId, op: r["op"] as ConditionOp };
    const value = sanitizeValue(r["value"], c);
    if (value !== undefined) cond.value = remapValue(value, maps.options.get(oldId));
    all.push(cond);
  }
  return all.length > 0 ? { all } : null;
}

function sanitizeKnockout(input: unknown, type: QuestionType, optionMap: Map<string, string> | undefined, c: Counter): KnockoutRule | null {
  const r = rec(input);
  if (!r || !canKnockout(type) || typeof r["op"] !== "string" || !OPS.has(r["op"])) return null;
  const rule: KnockoutRule = { op: r["op"] as ConditionOp, label: c.str(r["label"], LIMITS.label) };
  const value = sanitizeValue(r["value"], c);
  if (value !== undefined) rule.value = remapValue(value, optionMap);
  return rule;
}

/**
 * Rebuild `input` sections so they can join a form whose ids in use are `taken` (updated in place).
 * `room` is how many more questions the form can take.
 */
export function sanitizeSections(
  input: unknown,
  kind: FormKind,
  taken: Set<string>,
  room: number = LIMITS.questionsTotal,
  sectionRoom: number = LIMITS.sections,
): Sanitized {
  const c = new Counter();
  const allowed = new Set<string>(typesFor(kind));
  const all = Array.isArray(input) ? input : [];
  const raw = all.slice(0, Math.max(0, sectionRoom));
  for (const dropped of all.slice(Math.max(0, sectionRoom))) {
    const items = rec(dropped)?.["items"];
    c.limited += Array.isArray(items) ? items.length : 0;
  }
  const maps: Maps = { questions: new Map(), options: new Map() };

  const claim = (id: unknown, prefix: IdPrefix): string => {
    const keep = typeof id === "string" && isValidId(id) && id.startsWith(prefix) && id !== DEFAULT_SECTION_ID && !taken.has(id);
    const out = keep ? (id as string) : newId(prefix, taken);
    taken.add(out);
    return out;
  };

  // pass 1: ids and option maps (conditions may point at any question in the batch)
  const prepared = raw.map((s) => {
    const sec = rec(s) ?? {};
    const sectionId = claim(sec["id"], "s");
    const items = (Array.isArray(sec["items"]) ? sec["items"] : []).slice(0, LIMITS.questionsTotal);
    const kept: Array<{ src: Rec; id: string; type: QuestionType; options: Option[] }> = [];
    for (const q of items) {
      const src = rec(q);
      const type = src?.["type"];
      if (!src || typeof type !== "string" || !ALL_TYPES.has(type) || !allowed.has(type)) {
        c.skipped++;
        continue;
      }
      if (room <= 0) {
        c.limited++;
        continue;
      }
      room--;
      const id = claim(src["id"], "q");
      if (typeof src["id"] === "string" && !maps.questions.has(src["id"])) maps.questions.set(src["id"], id);
      const optionMap = new Map<string, string>();
      const options: Option[] = [];
      if (OPTION_TYPES.has(type as QuestionType)) {
        const rawOptions = (Array.isArray(src["options"]) ? src["options"] : []).slice(0, LIMITS.options);
        for (const o of rawOptions) {
          const orec = rec(o);
          if (!orec) continue;
          const oid = claim(orec["id"], "o");
          if (typeof orec["id"] === "string" && !optionMap.has(orec["id"])) optionMap.set(orec["id"], oid);
          options.push({ id: oid, label: c.str(orec["label"], LIMITS.label) });
        }
        if (options.length === 0) options.push({ id: newId("o", taken), label: "" });
        if (typeof src["id"] === "string") maps.options.set(src["id"], optionMap);
      }
      kept.push({ src, id, type: type as QuestionType, options });
    }
    return { sec, sectionId, kept };
  });

  // pass 2: build
  const sections: Section[] = prepared.map(({ sec, sectionId, kept }) => {
    const items: Question[] = kept.map(({ src, id, type, options }) => {
      const q: Question = {
        id,
        type,
        label: c.str(src["label"], LIMITS.label),
        required: src["required"] === true,
        pii: type === "compensation" ? "sensitive_pii" : (src["pii"] === "pii" || src["pii"] === "sensitive_pii" ? (src["pii"] as PiiClass) : "none"),
      };
      const help = c.str(src["help"], LIMITS.help);
      if (help) q.help = help;
      if (OPTION_TYPES.has(type)) {
        q.options = options;
        if (type === "multiple_choice" && src["allowOther"] === true) q.allowOther = true;
      }
      const validation = sanitizeValidation(type, src["validation"], c);
      if (validation) q.validation = validation;
      if (kind === "application") {
        const cond = sanitizeGroup(src["conditions"], maps, c);
        if (cond) q.conditions = cond;
        const own = typeof src["id"] === "string" ? maps.options.get(src["id"]) : undefined;
        const ko = sanitizeKnockout(src["knockout"], type, own, c);
        if (ko) q.knockout = ko;
      }
      return q;
    });
    const out: Section = { id: sectionId, title: c.str(sec["title"], LIMITS.label), items };
    const description = c.str(sec["description"], LIMITS.help);
    if (description) out.description = description;
    if (kind === "application") {
      const cond = sanitizeGroup(sec["conditions"], maps, c);
      if (cond) out.conditions = cond;
    }
    return out;
  });
  return { sections, skipped: c.skipped, trimmed: c.trimmed, limited: c.limited };
}

/**
 * The form that results from starting `current` from `template`: the locked default block stays exactly
 * as it is (only the declaration wording may come from the template); every other section is rebuilt.
 */
export function sanitizeTemplate(template: unknown, current: FormSchema): { schema: FormSchema; skipped: number; trimmed: number; limited: number } {
  const t = rec(template) ?? {};
  const c = new Counter();
  const layout = rec(t["settings"])?.["layout"];
  const settings = { layout: layout === "stepper" || layout === "single" ? layout : current.settings.layout };
  const incoming = (Array.isArray(t["sections"]) ? t["sections"] : []) as unknown[];

  let lead: Section[] = [];
  let rest = incoming;
  const taken = new Set<string>();
  if (current.kind === "application") {
    const own = current.sections.find((s) => s.id === DEFAULT_SECTION_ID);
    const theirs = incoming.map(rec).find((s) => s?.["id"] === DEFAULT_SECTION_ID);
    const wording = (Array.isArray(theirs?.["items"]) ? (theirs["items"] as unknown[]) : [])
      .map(rec)
      .find((q) => q?.["id"] === "qdeclaration" || q?.["system"] === "declaration")?.["label"];
    if (own) {
      const label = typeof wording === "string" && wording.trim() !== "" ? c.str(wording, LIMITS.label) : null;
      lead = [
        {
          ...own,
          items: own.items.map((q) => (q.system === "declaration" && label ? { ...q, label } : q)),
        },
      ];
    }
    rest = incoming.filter((s) => rec(s)?.["id"] !== DEFAULT_SECTION_ID);
    for (const s of lead) {
      taken.add(s.id);
      for (const q of s.items) taken.add(q.id);
    }
  }
  const leadQuestions = lead.reduce((n, s) => n + s.items.length, 0);
  const body = sanitizeSections(rest, current.kind, taken, LIMITS.questionsTotal - leadQuestions, LIMITS.sections - lead.length);
  return {
    schema: { schemaVersion: 1, kind: current.kind, settings, sections: [...lead, ...body.sections] },
    skipped: body.skipped,
    trimmed: body.trimmed + c.trimmed,
    limited: body.limited,
  };
}

// ---- engine gate ------------------------------------------------------------------------------------

/** Blank texts are "to do" items for the author, not errors; fill them so the engine reports the rest. */
function fillBlanks(schema: FormSchema): FormSchema {
  const fill = (t: string) => (t.trim() === "" ? "x" : t);
  return {
    ...schema,
    sections: schema.sections.map((s) => ({
      ...s,
      title: fill(s.title),
      items: s.items.map((q) => ({
        ...q,
        label: fill(q.label),
        ...(q.options ? { options: q.options.map((o) => ({ ...o, label: fill(o.label) })) } : {}),
      })),
    })),
  };
}

/**
 * Run U07's `validateSchema` over the sections from `firstNew` on (imports, templates) and repair what
 * it refuses: an invalid condition or knockout is cleared, any other offending question is dropped.
 * Returns the repaired schema and how many questions were dropped.
 */
export function repairWithEngine(schema: FormSchema, firstNew: number): { schema: FormSchema; dropped: number } {
  let current = schema;
  let dropped = 0;
  for (let round = 0; round < 4; round++) {
    const errors = validateSchemaAs(fillBlanks(current), current.kind)
      .map((e) => ({ e, at: parseErrorPath(e.path) }))
      .filter((x) => x.at !== null && x.at.section >= firstNew);
    if (errors.length === 0) break;
    const clearConditions = new Set<string>();
    const clearKnockout = new Set<string>();
    const drop = new Set<string>();
    const clearSection = new Set<string>();
    for (const { e, at } of errors) {
      if (!at || e.code === "schema_too_large") continue;
      const section = current.sections[at.section];
      if (!section) continue;
      if (at.question === null) {
        if (at.rest.startsWith(".conditions")) clearSection.add(section.id);
        continue;
      }
      const q = section.items[at.question];
      if (!q) continue;
      if (at.rest.startsWith(".conditions")) clearConditions.add(q.id);
      else if (at.rest.startsWith(".knockout")) clearKnockout.add(q.id);
      else drop.add(q.id);
    }
    if (clearConditions.size + clearKnockout.size + drop.size + clearSection.size === 0) break;
    dropped += drop.size;
    current = {
      ...current,
      sections: current.sections.map((s, si) => {
        if (si < firstNew) return s;
        const next: Section = { ...s, items: s.items.filter((q) => !drop.has(q.id)).map((q) => {
          let out = q;
          if (clearConditions.has(q.id)) out = { ...out, conditions: null };
          if (clearKnockout.has(q.id)) out = { ...out, knockout: null };
          return out;
        }) };
        if (clearSection.has(s.id)) next.conditions = null;
        return next;
      }),
    };
  }
  return { schema: current, dropped };
}
