import { FormHelperText, FormLabel } from "@mui/material";
import type { Editor } from "@tiptap/react";
import {
  lazy,
  Suspense,
  useDeferredValue,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { useController, type Control, type FieldValues, type Path } from "react-hook-form";
import { SafeHtml } from "@/modules/messaging/components/SafeHtml";
import { useFieldControl } from "@/shared/components/fields/TextField";
import { MAX_TEXT, richTextProblem, richTextStats } from "./limits";

// The editor (Tiptap, ProseMirror) is a separate chunk: it loads when a field is first shown, and
// the public careers bundle never contains it.
const RichTextEditor = lazy(() => import("./RichTextEditor"));

export interface RichTextFieldProps<T extends FieldValues> {
  name: Path<T>;
  /** Defaults to the surrounding <FormProvider>'s control. */
  control?: Control<T>;
  label: string;
  required?: boolean;
  hint?: string;
  /** Shows the text as a candidate sees it, without loading the editor. */
  readOnly?: boolean;
  className?: string;
  /** Receives the editor once it is loaded (tests, focus handling). */
  onEditor?(editor: Editor | null): void;
}

const KEYS_HINT =
  "Tab leaves the editor. Ctrl+K adds a link. Ctrl+] and Ctrl+[ indent and outdent list items. In the toolbar, use the arrow keys.";

/**
 * A job text (description, responsibilities, requirements) edited as rich text: bold, italic,
 * underline, two heading levels, bulleted and numbered lists, links. The form value is sanitised-form
 * HTML (`""` when empty); the server sanitises again on save. Shows the visible character count
 * against the 20,000 limit and warns about the other limits before a save can fail.
 */
export function RichTextField<T extends FieldValues>(props: RichTextFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const value = (field.value as string | null | undefined) ?? "";
  const uid = useId();
  const id = `${uid}-editor`;
  const labelId = `${uid}-label`;
  const hintId = `${uid}-hint`;
  const keysId = `${uid}-keys`;
  const errorId = `${uid}-error`;
  const countId = `${uid}-count`;

  const deferred = useDeferredValue(value);
  const problem = useMemo(() => richTextProblem(deferred), [deferred]);
  const chars = useMemo(() => (deferred ? richTextStats(deferred).chars : 0), [deferred]);
  const error = fieldState.error?.message ?? problem ?? undefined;
  const near = chars >= MAX_TEXT * 0.9;
  const [refused, setRefused] = useState(false);

  const focusEditor = useRef<Editor | null>(null);
  const { ref: setRef } = field;
  useEffect(() => {
    // react-hook-form focuses a field with errors through this ref.
    setRef({ focus: () => focusEditor.current?.commands.focus() });
  }, [setRef]);
  const { onEditor } = props;
  const gotEditor = useMemo(
    () => (ed: Editor | null) => {
      focusEditor.current = ed;
      onEditor?.(ed);
    },
    [onEditor],
  );

  const describedBy =
    [error ? errorId : null, props.hint ? hintId : null, keysId, countId]
      .filter(Boolean)
      .join(" ") || undefined;

  const label = (
    <FormLabel id={labelId} component="span" error={Boolean(error)} className="block">
      {props.label}
      {props.required ? (
        <>
          <span aria-hidden="true" className="ml-0.5 text-danger">
            *
          </span>
          <span className="sr-only"> (required)</span>
        </>
      ) : null}
    </FormLabel>
  );

  if (props.readOnly) {
    return (
      <div className={props.className ?? "flex flex-col gap-1"}>
        {label}
        <div
          role="group"
          aria-labelledby={labelId}
          className="rounded border border-line bg-surface-2 px-3 py-2"
        >
          {value ? (
            <SafeHtml html={value} policy="job" />
          ) : (
            <p className="m-0 text-sm text-ink-3">Nothing entered.</p>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={props.className ?? "flex flex-col gap-1"}>
      {label}
      <Suspense
        fallback={
          <div
            aria-busy="true"
            className="min-h-32 rounded border border-line bg-surface-2 p-3 text-sm text-ink-3"
          >
            Loading editor…
          </div>
        }
      >
        <RichTextEditor
          value={value}
          onChange={(html) => {
            setRefused(false);
            field.onChange(html);
          }}
          onBlur={field.onBlur}
          id={id}
          labelId={labelId}
          describedBy={describedBy}
          invalid={Boolean(error)}
          required={Boolean(props.required)}
          onEditor={gotEditor}
          onRefused={() => setRefused(true)}
        />
      </Suspense>
      <div className="flex flex-wrap items-start justify-between gap-x-4">
        <FormHelperText id={keysId} className="m-0">
          {KEYS_HINT}
        </FormHelperText>
        <FormHelperText id={countId} error={chars > MAX_TEXT} className="m-0">
          {chars.toLocaleString("en-IN")} of {MAX_TEXT.toLocaleString("en-IN")} characters
        </FormHelperText>
      </div>
      {props.hint ? <FormHelperText id={hintId}>{props.hint}</FormHelperText> : null}
      {error ? (
        <FormHelperText id={errorId} error>
          {error}
        </FormHelperText>
      ) : null}
      {/* Spoken once when the text nears the limit, and when an edit is refused. */}
      <span aria-live="polite" className="sr-only">
        {refused
          ? "That edit was refused: the text would be far too large."
          : near
            ? chars > MAX_TEXT
              ? `Over the limit by ${(chars - MAX_TEXT).toLocaleString("en-IN")} characters.`
              : `Less than ${(Math.ceil((MAX_TEXT - chars) / 500) * 500).toLocaleString("en-IN")} characters left.`
            : ""}
      </span>
    </div>
  );
}
