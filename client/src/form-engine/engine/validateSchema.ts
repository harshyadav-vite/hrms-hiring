import {
  CHECKLIST_TYPES,
  CHOICE_TYPES,
  CONDITION_OPS,
  DEFAULT_BLOCK,
  DEFAULT_SECTION_ID,
  FILE_KINDS,
  FILE_MAX_FILES_LIMIT,
  FILE_MAX_MB_LIMIT,
  FORMATS,
  MAX_CONDITIONS,
  MAX_DEGREE_SUGGESTIONS,
  MAX_HELP,
  MAX_IN_VALUES,
  MAX_LABEL,
  MAX_OPTION_SOURCE_NAME,
  MAX_OPTIONS,
  MAX_QUESTIONS,
  MAX_SECTIONS,
  LAYOUTS,
  NO_KNOCKOUT_TYPES,
  OPTION_SOURCE_TYPES,
  PII_CLASSES,
  QUESTION_TYPES,
  SYSTEM_FIELDS,
  TEXT_HARD_MAX,
  type SchemaCode,
} from "./constants";
import { SCHEMA_MESSAGES } from "./messages";
import { patternProblem } from "./pattern";
import { has, isInt, isIsoDate, isNumber, isRec, stripText, textLen, type Rec } from "./values";
import type { FormSchema } from "../schema";

/**
 * validateSchema: is this form schema acceptable? Returns [] or a list of {path, code, message}.
 * Twin of `server/apps/forms/engine/schema.py` (read the header there): structure first, and when
 * anything is malformed only those errors are returned; then the semantic rules.
 */
export interface SchemaError {
  path: string;
  code: SchemaCode;
  message: string;
}

const ID_CHARS = /^[a-z0-9]+$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const OPTION_SOURCE_KEYS = ["id", "name", "type"];

function goodId(value: unknown, prefix: string): boolean {
  return (
    typeof value === "string" &&
    value.length >= 6 &&
    value.length <= 24 &&
    value.startsWith(prefix) &&
    ID_CHARS.test(value.slice(1))
  );
}

function blank(value: unknown): boolean {
  return typeof value !== "string" || stripText(value) === "";
}

class Errors {
  items: SchemaError[] = [];
  add(path: string, code: SchemaCode): void {
    this.items.push({ path, code, message: SCHEMA_MESSAGES[code] });
  }
}

const inList = (list: readonly unknown[], v: unknown): boolean => list.includes(v);
const isStr = (v: unknown): v is string => typeof v === "string";

// ---- step 1: structure ----

function structureConditions(value: unknown, path: string, errs: Errors): void {
  if (value === null || value === undefined) return;
  if (!isRec(value) || !Array.isArray(value.all)) {
    errs.add(path, "structure");
    return;
  }
  value.all.forEach((c: unknown, i: number) => {
    if (!isRec(c) || !isStr(c.questionId) || !isStr(c.op))
      errs.add(`${path}.all[${i}]`, "structure");
  });
}

/** `optionSource` and `degreeSuggestions`: strict shape, unknown keys refused (U55). */
function structureLists(q: Rec, path: string, errs: Errors): void {
  const source = q.optionSource;
  if (source !== null && source !== undefined) {
    if (
      !isRec(source) ||
      Object.keys(source).sort().join() !== OPTION_SOURCE_KEYS.join() ||
      !inList(OPTION_SOURCE_TYPES, source.type) ||
      !isStr(source.id) ||
      !UUID.test(source.id) ||
      blank(source.name) ||
      textLen(source.name as string) > MAX_OPTION_SOURCE_NAME ||
      !inList(CHOICE_TYPES, q.type)
    ) {
      errs.add(`${path}.optionSource`, "option_source");
    }
  }
  const suggestions = q.degreeSuggestions;
  if (
    suggestions !== null &&
    suggestions !== undefined &&
    (q.type !== "education" || !Array.isArray(suggestions) || suggestions.some((s: unknown) => blank(s)))
  ) {
    errs.add(`${path}.degreeSuggestions`, "structure");
  }
}

function structureQuestion(q: unknown, path: string, errs: Errors): void {
  if (!isRec(q)) {
    errs.add(path, "structure");
    return;
  }
  if (!isStr(q.id)) errs.add(`${path}.id`, "structure");
  if (!inList(QUESTION_TYPES, q.type)) errs.add(`${path}.type`, "structure");
  if (blank(q.label)) errs.add(`${path}.label`, "structure");
  if (typeof q.required !== "boolean") errs.add(`${path}.required`, "structure");
  if (!inList(PII_CLASSES, q.pii)) errs.add(`${path}.pii`, "structure");
  if (q.help !== null && q.help !== undefined && !isStr(q.help))
    errs.add(`${path}.help`, "structure");
  if (q.system !== null && q.system !== undefined && !inList(SYSTEM_FIELDS, q.system)) {
    errs.add(`${path}.system`, "structure");
  }
  if (q.locked !== null && q.locked !== undefined && typeof q.locked !== "boolean") {
    errs.add(`${path}.locked`, "structure");
  }
  if (q.allowOther !== null && q.allowOther !== undefined && typeof q.allowOther !== "boolean") {
    errs.add(`${path}.allowOther`, "structure");
  }
  if (q.options !== null && q.options !== undefined) {
    if (!Array.isArray(q.options)) errs.add(`${path}.options`, "structure");
    else {
      q.options.forEach((o: unknown, i: number) => {
        if (!isRec(o) || !isStr(o.id) || blank(o.label))
          errs.add(`${path}.options[${i}]`, "structure");
      });
    }
  }
  structureLists(q, path, errs);
  if (q.validation !== null && q.validation !== undefined && !isRec(q.validation)) {
    errs.add(`${path}.validation`, "structure");
  }
  structureConditions(q.conditions, `${path}.conditions`, errs);
  const ko = q.knockout;
  if (ko !== null && ko !== undefined && (!isRec(ko) || !isStr(ko.op) || !isStr(ko.label))) {
    errs.add(`${path}.knockout`, "structure");
  }
}

function structure(schema: unknown, kind: string, errs: Errors): void {
  if (!isRec(schema)) {
    errs.add("", "structure");
    return;
  }
  if (!isInt(schema.schemaVersion) || schema.schemaVersion !== 1)
    errs.add("schemaVersion", "schema_version");
  if (!inList(["application", "checklist"], schema.kind)) errs.add("kind", "structure");
  else if (schema.kind !== kind) errs.add("kind", "kind_mismatch");
  const settings = schema.settings;
  if (!isRec(settings) || !inList(LAYOUTS, settings.layout))
    errs.add("settings.layout", "structure");
  const sections = schema.sections;
  if (!Array.isArray(sections)) {
    errs.add("sections", "structure");
    return;
  }
  sections.forEach((s: unknown, si: number) => {
    const sp = `sections[${si}]`;
    if (!isRec(s)) {
      errs.add(sp, "structure");
      return;
    }
    if (!isStr(s.id)) errs.add(`${sp}.id`, "structure");
    if (blank(s.title)) errs.add(`${sp}.title`, "structure");
    if (s.description !== null && s.description !== undefined && !isStr(s.description)) {
      errs.add(`${sp}.description`, "structure");
    }
    structureConditions(s.conditions, `${sp}.conditions`, errs);
    if (!Array.isArray(s.items)) {
      errs.add(`${sp}.items`, "structure");
      return;
    }
    s.items.forEach((q: unknown, qi: number) => structureQuestion(q, `${sp}.items[${qi}]`, errs));
  });
}

// ---- step 2: rules ----

/** Does `value` fit the operator? (Shared by conditions and knockout rules.) */
function valueOk(op: string, value: unknown): boolean {
  if (!inList(CONDITION_OPS, op)) return false;
  if (op === "is_answered" || op === "is_empty") return true;
  const scalar = (v: unknown): boolean => isStr(v) || typeof v === "boolean" || isNumber(v);
  if (op === "in" || op === "not_in") return Array.isArray(value) && value.every(scalar);
  if (op === "equals" || op === "not_equals") return scalar(value);
  if (op === "contains") return isStr(value);
  return isNumber(value) || isIsoDate(value);
}

function tooManyValues(op: string, value: unknown): boolean {
  return (op === "in" || op === "not_in") && Array.isArray(value) && value.length > MAX_IN_VALUES;
}

function checkConditionGroup(group: unknown, seen: Set<string>, path: string, errs: Errors): void {
  if (!isRec(group)) return;
  const all = group.all as Rec[];
  if (all.length > MAX_CONDITIONS) {
    errs.add(path, "schema_too_large");
    return;
  }
  all.forEach((c, i) => {
    const cp = `${path}.all[${i}]`;
    if (!seen.has(c.questionId as string)) errs.add(cp, "condition_ref");
    if (tooManyValues(c.op as string, c.value)) errs.add(cp, "schema_too_large");
    else if (!valueOk(c.op as string, c.value)) errs.add(cp, "condition_value");
  });
}

const intGe0 = (v: unknown): boolean => isInt(v) && v >= 0;

function checkValidation(q: Rec, path: string, errs: Errors): void {
  const v = (isRec(q.validation) ? q.validation : {}) as Rec;
  const vp = `${path}.validation`;
  for (const key of [
    "minLength",
    "maxLength",
    "minSelected",
    "maxSelected",
    "minRows",
    "decimals",
  ]) {
    if (has(v, key) && !intGe0(v[key])) errs.add(`${vp}.${key}`, "validation_invalid");
  }
  for (const key of ["minLength", "maxLength"]) {
    if (has(v, key) && intGe0(v[key]) && (v[key] as number) > TEXT_HARD_MAX) {
      errs.add(`${vp}.${key}`, "validation_invalid");
    }
  }
  for (const [lo, hi] of [
    ["minLength", "maxLength"],
    ["minSelected", "maxSelected"],
    ["min", "max"],
  ] as const) {
    const a = v[lo];
    const b = v[hi];
    if (has(v, lo) && has(v, hi) && isNumber(a) && isNumber(b) && a > b)
      errs.add(vp, "validation_invalid");
  }
  for (const key of ["min", "max"]) {
    if (has(v, key) && !isNumber(v[key])) errs.add(`${vp}.${key}`, "validation_invalid");
  }
  for (const key of ["minDate", "maxDate"]) {
    if (has(v, key) && !isIsoDate(v[key])) errs.add(`${vp}.${key}`, "validation_invalid");
  }
  if (
    has(v, "minDate") &&
    has(v, "maxDate") &&
    isIsoDate(v.minDate) &&
    isIsoDate(v.maxDate) &&
    v.minDate > v.maxDate
  ) {
    errs.add(vp, "validation_invalid");
  }
  if (has(v, "scaleMax") && !(isInt(v.scaleMax) && (v.scaleMax === 5 || v.scaleMax === 10))) {
    errs.add(`${vp}.scaleMax`, "validation_invalid");
  }
  if (has(v, "format") && !inList(FORMATS, v.format))
    errs.add(`${vp}.format`, "validation_invalid");
  if (
    has(v, "accept") &&
    !(
      Array.isArray(v.accept) &&
      v.accept.length > 0 &&
      v.accept.every((a: unknown) => inList(FILE_KINDS, a))
    )
  ) {
    errs.add(`${vp}.accept`, "validation_invalid");
  }
  if (
    has(v, "maxSizeMb") &&
    !(isNumber(v.maxSizeMb) && v.maxSizeMb > 0 && v.maxSizeMb <= FILE_MAX_MB_LIMIT)
  ) {
    errs.add(`${vp}.maxSizeMb`, "file_limit");
  }
  if (
    has(v, "maxFiles") &&
    !(isInt(v.maxFiles) && v.maxFiles >= 1 && v.maxFiles <= FILE_MAX_FILES_LIMIT)
  ) {
    errs.add(`${vp}.maxFiles`, "file_limit");
  }
  for (const key of ["patternMessage", "domainHint", "minLabel", "maxLabel"]) {
    if (has(v, key) && !isStr(v[key])) errs.add(`${vp}.${key}`, "validation_invalid");
  }
  if (has(v, "mustBeTrue") && typeof v.mustBeTrue !== "boolean")
    errs.add(`${vp}.mustBeTrue`, "validation_invalid");
  if (has(v, "pattern")) {
    if (!isStr(v.pattern)) errs.add(`${vp}.pattern`, "validation_invalid");
    else if (patternProblem(v.pattern)) errs.add(`${vp}.pattern`, "invalid_pattern");
  }
}

function hasConditions(group: unknown): boolean {
  return isRec(group) && Array.isArray(group.all) && group.all.length > 0;
}

function checkDefaultItem(q: Rec, index: number, path: string, errs: Errors): void {
  const spec = DEFAULT_BLOCK[index];
  if (!spec) return;
  const [, system, qtype] = spec;
  const v = (isRec(q.validation) ? q.validation : {}) as Rec;
  let bad =
    q.system !== system ||
    q.type !== qtype ||
    q.locked !== true ||
    q.required !== true ||
    hasConditions(q.conditions);
  if (system === "email" && v.format !== "email") bad = true;
  if (system === "resume") {
    const accept = v.accept;
    const okAccept = Array.isArray(accept) && accept.length === 1 && accept[0] === "pdf";
    if (!(okAccept && isNumber(v.maxSizeMb) && v.maxSizeMb <= 5 && v.maxFiles === 1)) bad = true;
  }
  if (system === "declaration" && v.mustBeTrue !== true) bad = true;
  if (bad) errs.add(path, "default_block_invalid");
}

function checkRules(schema: Rec, errs: Errors): void {
  const isApp = schema.kind === "application";
  const sections = schema.sections as Rec[];
  const seenIds = new Set<string>();
  const seenQuestions = new Set<string>();

  if (isApp) {
    const first = sections[0];
    const ids = first ? (first.items as Rec[]).slice(0, 5).map((q) => q.id) : [];
    const expected = DEFAULT_BLOCK.map((d) => d[0]);
    if (
      !first ||
      first.id !== DEFAULT_SECTION_ID ||
      ids.length !== expected.length ||
      ids.some((id, i) => id !== expected[i])
    ) {
      errs.add("sections[0]", "default_block_missing");
    } else if (hasConditions(first.conditions)) {
      errs.add("sections[0].conditions", "default_block_invalid");
    }
  }

  sections.forEach((s, si) => {
    const sp = `sections[${si}]`;
    const sid = s.id as string;
    if (!goodId(sid, "s")) errs.add(`${sp}.id`, "bad_id");
    if (seenIds.has(sid)) errs.add(`${sp}.id`, "duplicate_id");
    seenIds.add(sid);
    checkConditionGroup(s.conditions, seenQuestions, `${sp}.conditions`, errs);
    if (
      textLen(s.title as string) > MAX_LABEL ||
      textLen((s.description as string) ?? "") > MAX_HELP
    ) {
      errs.add(sp, "text_too_long");
    }
    const inDefault = isApp && sid === DEFAULT_SECTION_ID;
    (s.items as Rec[]).forEach((q, qi) => {
      const qp = `${sp}.items[${qi}]`;
      const qid = q.id as string;
      const qtype = q.type as string;
      if (textLen(q.label as string) > MAX_LABEL || textLen((q.help as string) ?? "") > MAX_HELP) {
        errs.add(qp, "text_too_long");
      }
      if (!goodId(qid, "q")) errs.add(`${qp}.id`, "bad_id");
      if (seenIds.has(qid)) errs.add(`${qp}.id`, "duplicate_id");
      seenIds.add(qid);
      if (q.system !== null && q.system !== undefined) {
        const allowed = inDefault && qi < 5 && qid === DEFAULT_BLOCK[qi]?.[0];
        if (!allowed) errs.add(`${qp}.system`, "system_misplaced");
      }
      if (inDefault && qi < 5 && qid === DEFAULT_BLOCK[qi]?.[0]) checkDefaultItem(q, qi, qp, errs);
      if (!isApp && !inList(CHECKLIST_TYPES, qtype)) errs.add(`${qp}.type`, "forbidden_type");
      if (qtype === "compensation" && q.pii !== "sensitive_pii")
        errs.add(`${qp}.pii`, "compensation_pii");
      let options = (Array.isArray(q.options) ? q.options : []) as Rec[];
      if (options.length > MAX_OPTIONS) {
        errs.add(`${qp}.options`, "schema_too_large");
        options = options.slice(0, MAX_OPTIONS);
      }
      if (options.some((o) => textLen(o.label as string) > MAX_LABEL)) {
        errs.add(`${qp}.options`, "text_too_long");
      }
      if (inList(CHOICE_TYPES, qtype) && options.length === 0)
        errs.add(`${qp}.options`, "options_required");
      const suggestions = (Array.isArray(q.degreeSuggestions) ? q.degreeSuggestions : []) as string[];
      if (suggestions.length > MAX_DEGREE_SUGGESTIONS) errs.add(`${qp}.degreeSuggestions`, "schema_too_large");
      else if (suggestions.some((s) => textLen(s) > MAX_LABEL)) errs.add(`${qp}.degreeSuggestions`, "text_too_long");
      const optionIds = new Set<string>();
      options.forEach((o, oi) => {
        const oid = o.id as string;
        if (!goodId(oid, "o")) errs.add(`${qp}.options[${oi}].id`, "bad_id");
        if (optionIds.has(oid)) errs.add(`${qp}.options[${oi}].id`, "duplicate_id");
        optionIds.add(oid);
      });
      checkConditionGroup(q.conditions, seenQuestions, `${qp}.conditions`, errs);
      const ko = q.knockout;
      if (ko !== null && ko !== undefined) {
        const rule = ko as Rec;
        if (tooManyValues(rule.op as string, rule.value)) {
          errs.add(`${qp}.knockout`, "schema_too_large");
        } else if (
          !isApp ||
          inList(NO_KNOCKOUT_TYPES, qtype) ||
          blank(rule.label) ||
          !valueOk(rule.op as string, rule.value)
        ) {
          errs.add(`${qp}.knockout`, "knockout_invalid");
        }
      }
      checkValidation(q, qp, errs);
      seenQuestions.add(qid);
    });
  });
}

/** Cheap size caps on the outline, before anything is walked in depth. */
function tooLarge(schema: unknown, errs: Errors): boolean {
  if (!isRec(schema) || !Array.isArray(schema.sections)) return false;
  const sections = schema.sections as unknown[];
  if (sections.length > MAX_SECTIONS) {
    errs.add("sections", "schema_too_large");
    return true;
  }
  let total = 0;
  for (const s of sections) if (isRec(s) && Array.isArray(s.items)) total += s.items.length;
  if (total > MAX_QUESTIONS) {
    errs.add("sections", "schema_too_large");
    return true;
  }
  return false;
}

export function validateSchemaAs(
  schema: unknown,
  kind: "application" | "checklist",
): SchemaError[] {
  const errs = new Errors();
  if (tooLarge(schema, errs)) return errs.items;
  structure(schema, kind, errs);
  if (errs.items.length > 0) return errs.items;
  checkRules(schema as Rec, errs);
  return errs.items;
}

/** CONTRACTS signature: the kind is the schema's own `kind`. */
export function validateSchema(schema: FormSchema): SchemaError[] {
  const kind =
    (schema as { kind?: unknown } | null)?.kind === "checklist" ? "checklist" : "application";
  return validateSchemaAs(schema, kind);
}
