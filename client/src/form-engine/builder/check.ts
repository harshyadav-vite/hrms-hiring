// Minimal structural checks run live in the builder (empty labels, broken references, impossible limits).
// Full schema validation is U07's `validateSchema`; the host (U13) runs it before publishing.
import type { Condition, ConditionGroup, FormSchema, Question } from "../schema";
import { SCHEMA_MESSAGES } from "../engine/messages";
import { patternProblem } from "../engine/pattern";
import { validateSchemaAs } from "../engine/validateSchema";
import { LIMITS, opIsValidFor, OPTION_TYPES, valueKind } from "./rules";

export interface Issue {
  severity: "error" | "warning";
  code: string;
  message: string;
}

export interface CheckResult {
  /** Issues keyed by section id or question id. */
  byId: Map<string, Issue[]>;
  errors: number;
  warnings: number;
}

export function labelOf(q: Pick<Question, "label">): string {
  return q.label.trim() === "" ? "an untitled question" : `"${q.label.trim()}"`;
}

/** The engine's verdict on a pattern (dialect, 200 characters, quantifier and alternation caps). */
export function patternError(pattern: string): string | null {
  return patternProblem(pattern) ? SCHEMA_MESSAGES.invalid_pattern : null;
}

function valueMissing(c: { op: Condition["op"]; value?: Condition["value"] }, ref: Question): boolean {
  const kind = valueKind(ref.type, c.op);
  if (kind === "none") return false;
  const v = c.value;
  if (v === undefined || v === null) return true;
  if (typeof v === "string") return v.trim() === "";
  if (Array.isArray(v)) return v.length === 0;
  if (typeof v === "number") return Number.isNaN(v);
  return false;
}

/** An option-valued rule whose option no longer exists on the question ("other" counts while Other is on). */
function optionGone(rule: { op: Condition["op"]; value?: Condition["value"] }, q: Question): boolean {
  const kind = valueKind(q.type, rule.op);
  if (kind !== "option" && kind !== "options") return false;
  const ids = new Set((q.options ?? []).map((o) => o.id));
  if (q.type === "multiple_choice" && q.allowOther) ids.add("other");
  const v = rule.value;
  const values = typeof v === "string" ? [v] : Array.isArray(v) ? v : [];
  return values.some((x) => !ids.has(x));
}

export function checkSchema(schema: FormSchema): CheckResult {
  const byId = new Map<string, Issue[]>();
  let errors = 0;
  let warnings = 0;
  const add = (id: string, issue: Issue) => {
    const list = byId.get(id) ?? [];
    list.push(issue);
    byId.set(id, list);
    if (issue.severity === "error") errors++;
    else warnings++;
  };

  const position = new Map<string, number>();
  const byQuestion = new Map<string, Question>();
  const sectionStart: number[] = [];
  let n = 0;
  for (const s of schema.sections) {
    sectionStart.push(n);
    for (const q of s.items) {
      position.set(q.id, n++);
      byQuestion.set(q.id, q);
    }
  }

  const checkGroup = (ownerId: string, group: ConditionGroup | null | undefined, ownPosition: number) => {
    for (const c of group?.all ?? []) {
      const ref = byQuestion.get(c.questionId);
      const refPos = position.get(c.questionId);
      if (!ref || refPos === undefined) {
        add(ownerId, {
          severity: "error",
          code: "condition_missing",
          message: "A show-only-if condition points at a question that was deleted. Change or remove it.",
        });
      } else if (refPos >= ownPosition) {
        add(ownerId, {
          severity: "error",
          code: "condition_later",
          message: `A show-only-if condition depends on ${labelOf(ref)}, which now comes later. Move it back up or change the condition.`,
        });
      } else if (!opIsValidFor(ref.type, c.op)) {
        add(ownerId, {
          severity: "warning",
          code: "condition_op",
          message: `A show-only-if condition no longer fits ${labelOf(ref)} (its type changed). Pick the condition again.`,
        });
      } else if (valueMissing(c, ref)) {
        add(ownerId, { severity: "error", code: "condition_value", message: "A show-only-if condition has no value." });
      } else if (optionGone(c, ref)) {
        add(ownerId, {
          severity: "error",
          code: "condition_option",
          message: `A show-only-if condition uses an option of ${labelOf(ref)} that no longer exists. Choose the option again.`,
        });
      }
    }
  };

  schema.sections.forEach((section, si) => {
    if (section.title.trim() === "") {
      add(section.id, {
        severity: "error",
        code: "section_title",
        message: "Give this section a title.",
      });
    }
    if (section.items.length === 0) {
      add(section.id, { severity: "warning", code: "section_empty", message: "This section has no questions yet." });
    }
    checkGroup(section.id, section.conditions, sectionStart[si] ?? 0);

    for (const q of section.items) {
      const pos = position.get(q.id) ?? 0;
      if (q.label.trim() === "") add(q.id, { severity: "error", code: "label", message: "Write the question." });
      if (OPTION_TYPES.has(q.type)) {
        const options = q.options ?? [];
        if (options.length === 0) {
          add(q.id, { severity: "error", code: "options_none", message: "Add at least one option." });
        }
        if (options.some((o) => o.label.trim() === "")) {
          add(q.id, { severity: "error", code: "option_label", message: "An option has no text." });
        }
        const labels = options.map((o) => o.label.trim().toLowerCase()).filter(Boolean);
        if (new Set(labels).size !== labels.length) {
          add(q.id, { severity: "warning", code: "option_duplicate", message: "Two options have the same text." });
        }
      }
      const v = q.validation ?? {};
      const pairs: Array<[string, number | undefined, number | undefined]> = [
        ["Minimum length is above maximum length.", v.minLength, v.maxLength],
        ["Minimum selections is above maximum selections.", v.minSelected, v.maxSelected],
        ["Minimum is above maximum.", v.min, v.max],
      ];
      for (const [message, lo, hi] of pairs) {
        if (lo !== undefined && hi !== undefined && lo > hi) add(q.id, { severity: "error", code: "range", message });
      }
      if (v.minDate && v.maxDate && v.minDate > v.maxDate) {
        add(q.id, { severity: "error", code: "range", message: "Earliest date is after latest date." });
      }
      if (v.maxLength !== undefined && v.maxLength > LIMITS.textMaxLength) {
        add(q.id, { severity: "error", code: "range", message: `Maximum length cannot be above ${LIMITS.textMaxLength} characters.` });
      }
      if (v.pattern && patternError(v.pattern)) {
        add(q.id, { severity: "error", code: "pattern", message: SCHEMA_MESSAGES.invalid_pattern });
      }
      if (q.type === "file" && (!v.accept || v.accept.length === 0)) {
        add(q.id, { severity: "error", code: "accept", message: "Choose at least one allowed file format." });
      }
      if (q.type === "compensation" && q.pii !== "sensitive_pii") {
        add(q.id, { severity: "error", code: "pii", message: "Compensation questions must be marked sensitive." });
      }
      checkGroup(q.id, q.conditions, pos);
      if (q.knockout) {
        if (q.knockout.label.trim() === "") {
          add(q.id, { severity: "error", code: "knockout_label", message: "Give the knockout flag a label." });
        }
        if (!opIsValidFor(q.type, q.knockout.op)) {
          add(q.id, { severity: "warning", code: "knockout_op", message: "The knockout rule no longer fits this question's type." });
        } else if (valueMissing(q.knockout, q)) {
          add(q.id, { severity: "error", code: "knockout_value", message: "The knockout rule has no value." });
        } else if (optionGone(q.knockout, q)) {
          add(q.id, { severity: "error", code: "knockout_option", message: "The knockout rule uses an option that no longer exists. Choose the option again." });
        }
      }
    }
  });
  return { byId, errors, warnings };
}

// ---- the engine's verdict ---------------------------------------------------------------------------

/** Key under which problems with the form as a whole (size caps, layout, kind) are reported. */
export const FORM_KEY = "$form";

/** `sections[2].items[1].validation.min` -> section index, question index and the rest of the path. */
export function parseErrorPath(path: string): { section: number; question: number | null; rest: string } | null {
  const m = /^sections\[(\d+)\](?:\.items\[(\d+)\])?(.*)$/.exec(path);
  if (!m) return null;
  return { section: Number(m[1]), question: m[2] === undefined ? null : Number(m[2]), rest: m[3] ?? "" };
}

/**
 * The builder's own checks plus U07's `validateSchema`: whatever the engine would refuse at publish is
 * shown on the section or question it points at (so "No problems found" means publish accepts the form).
 * The local checks give the friendlier wording; an engine error is added only where the local checks
 * found no error for the same item.
 */
export function checkSchemaFull(schema: FormSchema): CheckResult {
  const local = checkSchema(schema);
  const byId = new Map<string, Issue[]>();
  for (const [id, issues] of local.byId) byId.set(id, [...issues]);
  const add = (id: string, issue: Issue) => {
    const list = byId.get(id) ?? [];
    if (!list.some((i) => i.code === issue.code && i.message === issue.message)) list.push(issue);
    byId.set(id, list);
  };
  const hasError = (id: string) => (local.byId.get(id) ?? []).some((i) => i.severity === "error");

  for (const e of validateSchemaAs(schema, schema.kind)) {
    const at = parseErrorPath(e.path);
    const section = at ? schema.sections[at.section] : undefined;
    const id = !at || !section ? FORM_KEY : at.question === null ? section.id : (section.items[at.question]?.id ?? section.id);
    if (hasError(id)) continue;
    add(id, { severity: "error", code: `engine_${e.code}`, message: e.message });
  }

  let errors = 0;
  let warnings = 0;
  for (const issues of byId.values()) {
    for (const i of issues) {
      if (i.severity === "error") errors++;
      else warnings++;
    }
  }
  return { byId, errors, warnings };
}
