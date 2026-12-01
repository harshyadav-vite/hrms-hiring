import { FormHelperText, FormLabel } from "@mui/material";
import { useId, type ReactNode } from "react";

/** The attributes every control inside a FieldShell must receive (accessibility guide, section 7). */
export interface ControlA11y {
  id: string;
  "aria-describedby": string | undefined;
  "aria-invalid": boolean;
  "aria-required": boolean | undefined;
}

export interface FieldShellProps {
  label: string;
  required?: boolean | undefined;
  /** Format hint shown before submission, e.g. "DD-MM-YYYY". */
  hint?: string | undefined;
  error?: string | undefined;
  /** Optional id to use for the control (default: generated). */
  id?: string | undefined;
  className?: string;
  children: (a11y: ControlA11y) => ReactNode;
}

/**
 * A real visible label above the control, a hint, and an error tied to the control with
 * aria-describedby; aria-invalid and aria-required set. Every field in this folder renders through it.
 */
export function FieldShell({
  label,
  required,
  hint,
  error,
  id,
  className,
  children,
}: FieldShellProps) {
  const auto = useId();
  const controlId = id ?? auto;
  const hintId = `${controlId}-hint`;
  const errorId = `${controlId}-error`;
  const describedBy = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(" ");
  return (
    <div className={className ?? "flex flex-col gap-1"}>
      <FormLabel component="label" htmlFor={controlId} required={false} error={Boolean(error)}>
        {label}
        {required ? (
          <>
            <span aria-hidden="true" className="ml-0.5 text-danger">
              *
            </span>
            <span className="sr-only"> (required)</span>
          </>
        ) : null}
      </FormLabel>
      {children({
        id: controlId,
        "aria-describedby": describedBy || undefined,
        "aria-invalid": Boolean(error),
        "aria-required": required ? true : undefined,
      })}
      {hint ? <FormHelperText id={hintId}>{hint}</FormHelperText> : null}
      {error ? (
        <FormHelperText id={errorId} error>
          {error}
        </FormHelperText>
      ) : null}
    </div>
  );
}
