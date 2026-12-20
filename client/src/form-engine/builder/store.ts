// The builder's state: the FormSchema being edited, selection, undo/redo history and a debounced
// `onChange` emitter. One store per mounted <FormBuilder> (so the application form and the documents
// checklist can both be open), provided through context; `useBuilderStore(selector)` reads it.
import { createContext, useContext } from "react";
import { createStore, useStore, type StoreApi } from "zustand";
import type { FormSchema, OptionSource, QuestionType, Section } from "../schema";
import type { ListItem } from "./optionSource";
import { normalizeSchema } from "./defaults";
import * as ops from "./ops";
import type { DeletedRecord, QuestionPatch, Result } from "./ops";
import type { FormKind } from "./rules";

export type Selection = { type: "section" | "question"; id: string } | null;

export interface BuilderState {
  schema: FormSchema;
  kind: FormKind;
  selection: Selection;
  past: FormSchema[];
  future: FormSchema[];
  /** Asks the card of `id` to move focus to its label field (set after add/duplicate). */
  focusRequest: { id: string; n: number } | null;
  /** Last refusal (locked block etc.), for the live region. */
  notice: { text: string; n: number } | null;
}

export interface BuilderActions {
  select(selection: Selection, opts?: { focus?: boolean }): void;
  addSection(afterSectionId?: string): Result<{ section: Section }>;
  duplicateSection(id: string): Result<{ section: Section }>;
  deleteSection(id: string): Result<{ deleted: ops.DeletedSection }>;
  moveSection(id: string, toIndex: number): Result;
  updateSection(id: string, patch: Parameters<typeof ops.updateSection>[2]): Result;
  addQuestion(sectionId: string, type?: QuestionType, atIndex?: number): Result<{ question: { id: string } }>;
  duplicateQuestion(id: string): Result<{ question: { id: string } }>;
  deleteQuestion(id: string): Result<{ deleted: ops.DeletedQuestion }>;
  moveQuestion(id: string, toSectionId: string, toIndex: number): Result;
  updateQuestion(id: string, patch: QuestionPatch): Result;
  changeQuestionType(id: string, type: QuestionType): Result<{ lost: string[] }>;
  addOption(questionId: string, label?: string): Result<{ option: { id: string } }>;
  updateOption(questionId: string, optionId: string, label: string): Result;
  removeOption(questionId: string, optionId: string): Result;
  moveOption(questionId: string, from: number, to: number): Result;
  /** Copy a master list's items into a choice question (derived option ids) and remember the list (U55). */
  fillFromList(
    questionId: string,
    source: OptionSource,
    items: readonly ListItem[],
  ): Result<{ added: number; removed: number; renamed: number }>;
  /** Forget the list a question was filled from; the copied options stay. */
  unlinkList(questionId: string): Result;
  setLayout(layout: FormSchema["settings"]["layout"]): void;
  /** Start from a template: rebuilt and sanitised, the locked default block is kept. */
  replaceSchema(template: unknown): Result<{ skipped: number; trimmed: number; limited: number }>;
  appendSections(sections: unknown): Result<{ added: number; skipped: number; trimmed: number; limited: number }>;
  restoreDeleted(record: DeletedRecord): Result;
  undo(): boolean;
  redo(): boolean;
  /** Replace the content from outside (host reloaded the form). Clears history, never emits. */
  load(value: FormSchema): void;
  /** Send a pending change to `onChange` now. */
  flush(): void;
  /** True while an edit has not been sent to `onChange` yet. */
  hasPending(): boolean;
  dispose(): void;
  setOnChange(fn: ((next: FormSchema) => void) | undefined): void;
}

export type BuilderStore = StoreApi<BuilderState & BuilderActions>;

export interface CreateBuilderStoreOptions {
  value: FormSchema;
  kind: FormKind;
  onChange?: (next: FormSchema) => void;
  /** Default 300 ms. */
  debounceMs?: number;
  /** When false a repaired initial value (missing default block) is not emitted. */
  emitRepair?: boolean;
}

const HISTORY_LIMIT = 100;
const COALESCE_MS = 800;

export function createBuilderStore(options: CreateBuilderStoreOptions): BuilderStore {
  const debounceMs = options.debounceMs ?? 300;
  let onChange = options.onChange;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let pending = false;
  let lastCoalesce: { key: string; at: number } | null = null;
  let focusCounter = 0;
  let noticeCounter = 0;

  const initial = normalizeSchema(options.value, options.kind);

  const store: BuilderStore = createStore<BuilderState & BuilderActions>((set, get) => {
    const emit = () => {
      timer = undefined;
      if (!pending) return;
      pending = false;
      onChange?.(get().schema);
    };
    const schedule = () => {
      pending = true;
      if (timer !== undefined) clearTimeout(timer);
      timer = setTimeout(emit, debounceMs);
    };

    const cleanSelection = (schema: FormSchema, selection: Selection): Selection => {
      if (!selection) return selection;
      const exists =
        selection.type === "section"
          ? ops.findSection(schema, selection.id)
          : ops.findQuestion(schema, selection.id);
      return exists ? selection : null;
    };

    /** Apply a result; returns it unchanged so callers can read extras. `coalesce` merges rapid edits into one undo step. */
    const apply = <T extends object>(
      res: Result<T>,
      extra?: { coalesce?: string; select?: Selection; focus?: string },
    ): Result<T> => {
      if (!res.ok) {
        set({ notice: { text: res.reason, n: ++noticeCounter } });
        return res;
      }
      const state = get();
      if (res.schema === state.schema) return res;
      const now = Date.now();
      const merge =
        extra?.coalesce !== undefined &&
        lastCoalesce?.key === extra.coalesce &&
        now - lastCoalesce.at < COALESCE_MS &&
        state.past.length > 0;
      lastCoalesce = extra?.coalesce !== undefined ? { key: extra.coalesce, at: now } : null;
      const past = merge ? state.past : [...state.past, state.schema].slice(-HISTORY_LIMIT);
      const selection = extra?.select !== undefined ? extra.select : cleanSelection(res.schema, state.selection);
      set({
        schema: res.schema,
        past,
        future: [],
        selection,
        ...(extra?.focus ? { focusRequest: { id: extra.focus, n: ++focusCounter } } : {}),
      });
      schedule();
      return res;
    };

    const travel = (from: "past" | "future"): boolean => {
      const state = get();
      const stack = state[from];
      const target = stack[stack.length - 1];
      if (!target) return false;
      lastCoalesce = null;
      const rest = stack.slice(0, -1);
      set(
        from === "past"
          ? { schema: target, past: rest, future: [...state.future, state.schema], selection: cleanSelection(target, state.selection) }
          : { schema: target, future: rest, past: [...state.past, state.schema], selection: cleanSelection(target, state.selection) },
      );
      schedule();
      return true;
    };

    const neighbour = (schema: FormSchema, record: DeletedRecord): Selection => {
      if (record.kind === "section") {
        const s = schema.sections[Math.min(record.index, schema.sections.length - 1)];
        return s ? { type: "section", id: s.id } : null;
      }
      const section = ops.findSection(schema, record.sectionId)?.section;
      const q = section?.items[Math.min(record.index, (section?.items.length ?? 1) - 1)];
      if (q) return { type: "question", id: q.id };
      return section ? { type: "section", id: section.id } : null;
    };

    return {
      schema: initial,
      kind: options.kind,
      selection: null,
      past: [],
      future: [],
      focusRequest: null,
      notice: null,

      select: (selection, opts) =>
        set({
          selection,
          ...(opts?.focus && selection ? { focusRequest: { id: selection.id, n: ++focusCounter } } : {}),
        }),

      addSection: (afterId) => {
        const res = ops.addSection(get().schema, afterId);
        return apply(res, res.ok ? { select: { type: "section", id: res.section.id }, focus: res.section.id } : undefined);
      },
      duplicateSection: (id) => {
        const res = ops.duplicateSection(get().schema, id);
        return apply(res, res.ok ? { select: { type: "section", id: res.section.id }, focus: res.section.id } : undefined);
      },
      deleteSection: (id) => {
        const res = ops.deleteSection(get().schema, id);
        return apply(res, res.ok ? { select: neighbour(res.schema, res.deleted) } : undefined);
      },
      moveSection: (id, toIndex) => apply(ops.moveSection(get().schema, id, toIndex)),
      updateSection: (id, patch) => apply(ops.updateSection(get().schema, id, patch), { coalesce: `s:${id}:${Object.keys(patch).join(",")}` }),

      addQuestion: (sectionId, type, atIndex) => {
        const res = ops.addQuestion(get().schema, sectionId, type, atIndex);
        return apply(res, res.ok ? { select: { type: "question", id: res.question.id }, focus: res.question.id } : undefined);
      },
      duplicateQuestion: (id) => {
        const res = ops.duplicateQuestion(get().schema, id);
        return apply(res, res.ok ? { select: { type: "question", id: res.question.id }, focus: res.question.id } : undefined);
      },
      deleteQuestion: (id) => {
        const res = ops.deleteQuestion(get().schema, id);
        return apply(res, res.ok ? { select: neighbour(res.schema, res.deleted) } : undefined);
      },
      moveQuestion: (id, toSectionId, toIndex) => apply(ops.moveQuestion(get().schema, id, toSectionId, toIndex)),
      updateQuestion: (id, patch) =>
        apply(ops.updateQuestion(get().schema, id, patch), { coalesce: `q:${id}:${Object.keys(patch).join(",")}` }),
      changeQuestionType: (id, type) => apply(ops.changeQuestionType(get().schema, id, type)),
      addOption: (questionId, label) => apply(ops.addOption(get().schema, questionId, label)),
      updateOption: (questionId, optionId, label) =>
        apply(ops.updateOption(get().schema, questionId, optionId, label), { coalesce: `o:${optionId}` }),
      removeOption: (questionId, optionId) => apply(ops.removeOption(get().schema, questionId, optionId)),
      moveOption: (questionId, from, to) => apply(ops.moveOption(get().schema, questionId, from, to)),
      fillFromList: (questionId, source, items) => apply(ops.fillFromList(get().schema, questionId, source, items)),
      unlinkList: (questionId) => apply(ops.unlinkList(get().schema, questionId)),
      setLayout: (layout) => {
        apply({ ok: true, schema: ops.setLayout(get().schema, layout) });
      },
      replaceSchema: (template) => apply(ops.replaceWithTemplate(get().schema, template), { select: null }),
      appendSections: (sections) => apply(ops.appendSections(get().schema, sections)),
      restoreDeleted: (record) =>
        apply(ops.restoreDeleted(get().schema, record), {
          select: { type: record.kind, id: record.kind === "section" ? record.section.id : record.question.id },
          ...(record.kind === "question" ? { focus: record.question.id } : {}),
        }),

      undo: () => travel("past"),
      redo: () => travel("future"),

      load: (value) => {
        if (timer !== undefined) clearTimeout(timer);
        timer = undefined;
        pending = false;
        lastCoalesce = null;
        const schema = normalizeSchema(value, get().kind);
        set({ schema, past: [], future: [], selection: cleanSelection(schema, get().selection) });
      },
      hasPending: () => pending,
      flush: () => {
        if (timer !== undefined) clearTimeout(timer);
        emit();
      },
      dispose: () => {
        if (timer !== undefined) clearTimeout(timer);
        emit();
        onChange = undefined;
      },
      setOnChange: (fn) => {
        onChange = fn;
      },
    };
  });

  if (initial !== options.value && options.emitRepair !== false) {
    // The host handed us a form without the default block: tell it what we made of it.
    pending = true;
    timer = setTimeout(() => store.getState().flush(), debounceMs);
  }
  return store;
}

// ---- React binding ---------------------------------------------------------------------------------

export const BuilderStoreContext = createContext<BuilderStore | null>(null);

/** Read from the nearest builder store: `useBuilderStore((s) => s.schema)`. */
export function useBuilderStore<T>(selector: (state: BuilderState & BuilderActions) => T): T {
  const store = useContext(BuilderStoreContext);
  if (!store) throw new Error("useBuilderStore() needs a <FormBuilder> above it");
  return useStore(store, selector);
}

export function useBuilderStoreApi(): BuilderStore {
  const store = useContext(BuilderStoreContext);
  if (!store) throw new Error("useBuilderStoreApi() needs a <FormBuilder> above it");
  return store;
}
