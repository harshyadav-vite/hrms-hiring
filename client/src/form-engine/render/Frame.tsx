import { FormLabel } from "@mui/material";
import { useId, type ReactNode } from "react";

/** Attributes every control inside a Frame must receive (accessibility guide, section 7). */
export interface ControlA11y {
  id: string;
  "aria-describedby": string | undefined;
  "aria-invalid": boolean;
  "aria-required": boolean | undefined;
}

export interface FrameProps {
  id: string;
  label: string;
  required: boolean;
  help?: string | undefined;
  /** Error messages shown under the field. */
  errors: string[];
  /** "field": a <label> for one control. "group": <fieldset> + <legend> for radios, checkboxes... "inline": the control draws its own label
   * (a single checkbox such as the declaration). */
  kind: "field" | "group" | "inline";
  /** The question is locked (for example the verified email): add a visible hint. */
  lockedHint?: string | undefined;
  /** A status note shown first (checklist: why a document needs to be uploaded again). */
  note?: string | undefined;
  children: (a: ControlA11y) => ReactNode;
}

const labelClass = "text-sm font-medium text-ink-1";

export function RequiredMark({ required }: { required: boolean }) {
  // Words, not only an asterisk or colour (WCAG 1.4.1, 3.3.2).
  return required ? <span className="ml-1 text-xs font-normal text-ink-3">(required)</span> : null;
}

/**
 * Visible label above the control, optional help and the errors below it, wired together with
 * aria-describedby. Labels and help are plain text (never HTML); line breaks come from CSS.
 */
export function Frame({
  id,
  label,
  required,
  help,
  errors,
  kind,
  lockedHint,
  note,
  children,
}: FrameProps) {
  const uid = useId();
  const helpId = help ? `${id}-help` : undefined;
  const hintId = lockedHint ? `${uid}-hint` : undefined;
  const noteId = note ? `${uid}-note` : undefined;
  const errorId = errors.length > 0 ? `${id}-error` : undefined;
  const describedBy = [errorId, noteId, helpId, hintId].filter(Boolean).join(" ") || undefined;
  const a11y: ControlA11y = {
    id,
    "aria-describedby": describedBy,
    "aria-invalid": errors.length > 0,
    "aria-required": required ? true : undefined,
  };
  const below = (
    <>
      {note ? (
        <p id={noteId} className="m-0 text-sm font-medium text-danger">
          {note}
        </p>
      ) : null}
      {help ? (
        <p id={helpId} className="m-0 whitespace-pre-line text-sm text-ink-3">
          {help}
        </p>
      ) : null}
      {lockedHint ? (
        <p id={hintId} className="m-0 text-sm text-ink-3">
          {lockedHint}
        </p>
      ) : null}
      {errors.length > 0 ? (
        <div id={errorId} className="flex flex-col gap-0.5 text-sm text-danger">
          {errors.map((m) => (
            <p key={m} className="m-0">
              <span className="sr-only">Error: </span>
              {m}
            </p>
          ))}
        </div>
      ) : null}
    </>
  );

  if (kind === "group") {
    return (
      <fieldset
        aria-describedby={describedBy}
        data-invalid={errors.length > 0 ? "true" : undefined}
        className="m-0 flex min-w-0 flex-col gap-1.5 border-0 p-0"
      >
        <legend className={`${labelClass} mb-1 whitespace-pre-line p-0`}>
          {label}
          <RequiredMark required={required} />
        </legend>
        {children(a11y)}
        {below}
      </fieldset>
    );
  }
  if (kind === "inline") {
    return (
      <div className="flex flex-col gap-1.5">
        {children(a11y)}
        {below}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-1.5">
      <FormLabel
        component="label"
        htmlFor={id}
        className={`${labelClass} whitespace-pre-line`}
        sx={{ color: "var(--ink-1)", "&.Mui-focused": { color: "var(--ink-1)" } }}
      >
        {label}
        <RequiredMark required={required} />
      </FormLabel>
      {children(a11y)}
      {below}
    </div>
  );
}
