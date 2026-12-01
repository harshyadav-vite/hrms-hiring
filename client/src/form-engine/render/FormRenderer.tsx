import { Button, LinearProgress } from "@mui/material";
import {
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type Ref,
} from "react";
import { validateAnswers } from "../engine/answers";
import { visibility } from "../engine/logic";
import type { AnswerMap, FileRef, FormSchema, Question } from "../schema";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { describeError } from "./describeError";
import { ErrorSummary, type SummaryItem } from "./ErrorSummary";
import { buildSteps } from "./plan";
import { QuestionField } from "./QuestionField";

export interface FormRendererProps {
  schema: FormSchema;
  mode: "apply" | "preview" | "checklist" | "readonly";
  value: AnswerMap;
  onChange?: (next: AnswerMap) => void;
  /** Server field errors keyed by question id (messages). */
  errors?: Record<string, string[]>;
  layout?: "single" | "stepper";
  /** Upload a picked file at once (apply / checklist endpoints). Never called in preview. */
  uploader?: (file: File, q: Question) => Promise<FileRef>;
  /** Open a stored file (readonly / checklist). */
  fileViewer?: (ref: FileRef) => void;
  itemStatus?: Record<
    string,
    { state: "waiting" | "uploaded" | "verified" | "needs_reupload"; reason?: string }
  >;
  /** Question ids that cannot be edited (the verified email, verified checklist items). */
  lockedIds?: string[];
  /** readonly: compensation (and other sensitive answers) shown as "Hidden". */
  hideSensitive?: boolean;
  /** Stepper: called after a step passed validation and the person pressed Next (also on the last). */
  onSubmitStep?: (stepIndex: number) => void;
  disabled?: boolean;
  /**
   * Imperative handle (additive to CONTRACTS section 7): `validate()` checks every visible question,
   * shows the errors, focuses the first invalid field (switching step if needed) and returns true when
   * nothing is wrong. The host calls it from its own Submit button.
   */
  handleRef?: Ref<FormRendererHandle>;
}

export interface FormRendererHandle {
  validate: () => boolean;
}

const STATUS_LABEL = {
  waiting: "Waiting",
  uploaded: "Uploaded",
  verified: "Verified",
  needs_reupload: "Needs re-upload",
} as const;
const STATUS_TONE: Record<keyof typeof STATUS_LABEL, Tone> = {
  waiting: "neutral",
  uploaded: "info",
  verified: "success",
  needs_reupload: "danger",
};

const dedupe = (items: string[]): string[] => items.filter((m, i) => items.indexOf(m) === i);

function firstFocusable(el: Element | null): HTMLElement | null {
  if (!el) return null;
  if (el.matches("input,select,textarea,button")) return el as HTMLElement;
  return el.querySelector<HTMLElement>("input:not([type=hidden]),select,textarea,button");
}

/**
 * Renders a form schema: the public application form (apply), the builder preview (preview), a
 * submitted application (readonly) and the document checklist (checklist). Controlled: the host owns
 * `value`; hidden questions (conditions false) are unmounted and their answers removed from what
 * `onChange` emits. Validation is the shared engine, so the browser shows what the server will say.
 */
export function FormRenderer(props: FormRendererProps) {
  const { schema, mode, value, onChange, errors, lockedIds, hideSensitive, onSubmitStep } = props;
  const prefix = `fr${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const valueRef = useRef(value);
  useEffect(() => {
    valueRef.current = value;
  });
  const rootRef = useRef<HTMLDivElement>(null);
  const summaryRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const applyLike = mode === "apply" || mode === "preview";
  const layout = applyLike ? (props.layout ?? schema.settings.layout) : "single";
  const locked = useMemo(() => new Set(lockedIds ?? []), [lockedIds]);

  const vis = useMemo(() => visibility(schema, value), [schema, value]);
  const steps = useMemo(
    () => buildSteps(schema, vis.questions, vis.sections, applyLike),
    [schema, vis, applyLike],
  );
  const allErrors = useMemo(() => validateAnswers(schema, value), [schema, value]);

  const [revealed, setRevealed] = useState<ReadonlySet<string>>(new Set());
  const [edited, setEdited] = useState<ReadonlySet<string>>(new Set());
  const [summaryScope, setSummaryScope] = useState<string[] | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const [focusTick, setFocusTick] = useState(0);
  const [headingTick, setHeadingTick] = useState(0);

  const current = Math.min(stepIndex, Math.max(0, steps.length - 1));
  const questionById = useMemo(() => {
    const m = new Map<string, Question>();
    for (const s of schema.sections) for (const q of s.items) m.set(q.id, q);
    return m;
  }, [schema]);

  // Server errors arrive: show the summary and focus the first invalid field. Editing a field clears
  // its server message until the next response.
  useEffect(() => {
    setEdited(new Set());
    if (errors && Object.keys(errors).length > 0) {
      setSummaryScope([...questionById.keys()]);
      setFocusTick((t) => t + 1);
    }
  }, [errors, questionById]);

  const messagesFor = useCallback(
    (q: Question): string[] => {
      const server = edited.has(q.id) ? [] : (errors?.[q.id] ?? []);
      const local = revealed.has(q.id)
        ? (allErrors[q.id] ?? []).map((c) => describeError(q, c))
        : [];
      return dedupe([...server, ...local]);
    },
    [edited, errors, revealed, allErrors],
  );

  const emit = useCallback(
    (q: Question, next: unknown) => {
      if (!onChange) return;
      // Read the latest value: uploads and other async work finish after the render that started them.
      const map: Record<string, unknown> = { ...valueRef.current };
      if (next === undefined) delete map[q.id];
      else map[q.id] = next;
      // hidden questions leave the output
      const { questions } = visibility(schema, map);
      for (const id of questionById.keys()) if (!questions.has(id)) delete map[id];
      valueRef.current = map as AnswerMap;
      setEdited((prev) => new Set(prev).add(q.id));
      onChange(map as AnswerMap);
    },
    [onChange, schema, questionById],
  );

  const reveal = useCallback((ids: string[]) => {
    setRevealed((prev) => {
      if (ids.every((id) => prev.has(id))) return prev;
      return new Set([...prev, ...ids]);
    });
  }, []);

  const validateScope = useCallback(
    (ids: string[]): boolean => {
      reveal(ids);
      if (ids.some((id) => allErrors[id])) {
        setSummaryScope(ids);
        setFocusTick((t) => t + 1);
        return false;
      }
      setSummaryScope(null);
      return true;
    },
    [allErrors, reveal],
  );

  useImperativeHandle(
    props.handleRef,
    () => ({
      validate: () => {
        const ids = steps.flatMap((s) => s.questions.map((q) => q.id));
        const firstBad = steps.findIndex((s) => s.questions.some((q) => allErrors[q.id]));
        if (layout === "stepper" && firstBad >= 0) setStepIndex(firstBad);
        reveal(ids);
        if (ids.some((id) => allErrors[id])) {
          setSummaryScope(
            layout === "stepper" && firstBad >= 0
              ? (steps[firstBad]?.questions.map((q) => q.id) ?? ids)
              : ids,
          );
          setFocusTick((t) => t + 1);
          return false;
        }
        setSummaryScope(null);
        return true;
      },
    }),
    [steps, allErrors, layout, reveal],
  );

  // Focus the first invalid control after the errors are on screen.
  useEffect(() => {
    if (focusTick === 0) return;
    const invalid =
      rootRef.current?.querySelector('[aria-invalid="true"],[data-invalid="true"]') ?? null;
    firstFocusable(invalid)?.focus();
  }, [focusTick]);

  // A new step starts at its heading so screen readers read it.
  useEffect(() => {
    if (headingTick > 0) headingRef.current?.focus();
  }, [headingTick]);

  const fieldId = useCallback((q: Question) => `${prefix}-${q.id}`, [prefix]);

  const statusOf = (q: Question) => {
    const given = props.itemStatus?.[q.id];
    if (given) return given;
    if (mode === "checklist" && q.type === "file") {
      const has = Array.isArray(value[q.id]) && (value[q.id] as unknown[]).length > 0;
      return { state: has ? "uploaded" : "waiting" } as const;
    }
    return undefined;
  };

  const renderField = (q: Question) => {
    if (mode === "readonly") {
      return (
        <QuestionField
          key={q.id}
          q={q}
          id={fieldId(q)}
          value={value[q.id]}
          errors={[]}
          mode={mode}
          disabled={false}
          locked={false}
          hideSensitive={Boolean(hideSensitive)}
          onChange={() => undefined}
          onBlur={() => undefined}
          update={() => undefined}
          fileViewer={props.fileViewer}
        />
      );
    }
    const status = statusOf(q);
    const field = (
      <QuestionField
        q={q}
        id={fieldId(q)}
        value={value[q.id]}
        errors={messagesFor(q)}
        mode={mode}
        disabled={Boolean(props.disabled)}
        locked={locked.has(q.id) || (mode === "checklist" && status?.state === "verified")}
        hideSensitive={Boolean(hideSensitive)}
        onChange={(next) => emit(q, next)}
        onBlur={() => undefined}
        update={(fn) => emit(q, fn(valueRef.current[q.id]))}
        uploader={props.uploader}
        fileViewer={props.fileViewer}
        note={
          mode === "checklist" && status?.state === "needs_reupload"
            ? `Needs re-upload${status.reason ? `: ${status.reason}` : ""}`
            : undefined
        }
      />
    );
    return (
      <div
        key={q.id}
        role="presentation"
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) reveal([q.id]);
        }}
      >
        {mode === "checklist" ? (
          <div className="flex flex-col gap-2 rounded-ui border border-line bg-surface p-3">
            {status ? (
              <div className="flex items-center gap-2">
                <span className="sr-only">Status: </span>
                <ToneChip tone={STATUS_TONE[status.state]} label={STATUS_LABEL[status.state]} />
              </div>
            ) : null}
            {field}
          </div>
        ) : (
          field
        )}
      </div>
    );
  };

  const summaryItems: SummaryItem[] = useMemo(() => {
    if (!summaryScope) return [];
    const scope = new Set(summaryScope);
    const items: SummaryItem[] = [];
    for (const s of steps) {
      for (const q of s.questions) {
        if (!scope.has(q.id)) continue;
        const [message] = messagesFor(q);
        if (message) items.push({ questionId: q.id, fieldId: fieldId(q), label: q.label, message });
      }
    }
    return items;
  }, [summaryScope, steps, messagesFor, fieldId]);

  const goNext = () => {
    const step = steps[current];
    if (!step) return;
    if (mode === "apply" && !validateScope(step.questions.map((q) => q.id))) return;
    if (mode === "apply") onSubmitStep?.(current);
    if (current < steps.length - 1) {
      setStepIndex(current + 1);
      setSummaryScope(null);
      setHeadingTick((t) => t + 1);
    }
  };
  const goBack = () => {
    if (current === 0) return;
    setStepIndex(current - 1);
    setSummaryScope(null);
    setHeadingTick((t) => t + 1);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    if (layout !== "stepper" || e.key !== "Enter" || t.tagName !== "INPUT") return;
    const type = (t as HTMLInputElement).type;
    if (["checkbox", "radio", "button", "submit", "file"].includes(type)) return;
    e.preventDefault();
    goNext();
  };

  const summary = <ErrorSummary ref={summaryRef} items={summaryItems} root={rootRef} />;

  // ---- readonly ----
  if (mode === "readonly") {
    return (
      <div ref={rootRef} className="flex flex-col gap-6">
        {steps.map((s) => (
          <section
            key={s.id}
            aria-labelledby={`${prefix}-${s.id}-h`}
            className="flex flex-col gap-3"
          >
            <h2 id={`${prefix}-${s.id}-h`} className="m-0 text-lg font-semibold text-ink-1">
              {s.title}
            </h2>
            <dl className="m-0 flex flex-col gap-3">{s.questions.map(renderField)}</dl>
          </section>
        ))}
      </div>
    );
  }

  // ---- stepper ----
  if (layout === "stepper") {
    const step = steps[current];
    const last = current === steps.length - 1;
    return (
      <div ref={rootRef} role="presentation" onKeyDown={onKeyDown} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <p id={`${prefix}-progress`} className="m-0 text-sm text-ink-3">
            Step {current + 1} of {Math.max(1, steps.length)}
            {step ? `: ${step.title}` : ""}
          </p>
          <LinearProgress
            variant="determinate"
            value={steps.length === 0 ? 0 : ((current + 1) / steps.length) * 100}
            aria-labelledby={`${prefix}-progress`}
          />
        </div>
        {summary}
        {step ? (
          <section aria-labelledby={`${prefix}-${step.id}-h`} className="flex flex-col gap-5">
            <div className="flex flex-col gap-1">
              <h2
                id={`${prefix}-${step.id}-h`}
                ref={headingRef}
                tabIndex={-1}
                className="m-0 text-lg font-semibold text-ink-1 outline-none"
              >
                {step.title}
              </h2>
              {step.description ? (
                <p className="m-0 whitespace-pre-line text-ink-3">{step.description}</p>
              ) : null}
            </div>
            {step.questions.map(renderField)}
          </section>
        ) : null}
        <div className="flex flex-wrap justify-between gap-3">
          <Button
            type="button"
            variant="outlined"
            onClick={goBack}
            disabled={current === 0 || props.disabled}
            sx={{ minHeight: 44 }}
          >
            Back
          </Button>
          {mode === "preview" && last ? null : (
            <Button
              type="button"
              variant="contained"
              onClick={goNext}
              disabled={props.disabled}
              sx={{ minHeight: 44 }}
            >
              {last ? "Review and submit" : "Next"}
            </Button>
          )}
        </div>
      </div>
    );
  }

  // ---- single page ----
  return (
    <div ref={rootRef} className="flex flex-col gap-6">
      {summary}
      {steps.map((s) => (
        <section key={s.id} aria-labelledby={`${prefix}-${s.id}-h`} className="flex flex-col gap-5">
          <div className="flex flex-col gap-1">
            <h2 id={`${prefix}-${s.id}-h`} className="m-0 text-lg font-semibold text-ink-1">
              {s.title}
            </h2>
            {s.description ? (
              <p className="m-0 whitespace-pre-line text-ink-3">{s.description}</p>
            ) : null}
          </div>
          {s.questions.map(renderField)}
        </section>
      ))}
    </div>
  );
}
