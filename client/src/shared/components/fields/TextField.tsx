import { OutlinedInput } from "@mui/material";
import type { ReactNode } from "react";
import {
  useController,
  useFormContext,
  type Control,
  type FieldValues,
  type Path,
} from "react-hook-form";
import { FieldShell } from "./FieldShell";

export interface BaseFieldProps<T extends FieldValues> {
  name: Path<T>;
  /** Defaults to the surrounding <FormProvider>'s control. */
  control?: Control<T>;
  /** Visible label (required: a placeholder is not a label). */
  label: string;
  required?: boolean;
  hint?: string;
  disabled?: boolean;
  className?: string;
}

export interface TextFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  type?: "text" | "email" | "password" | "url" | "search" | "number";
  multiline?: boolean;
  rows?: number;
  maxLength?: number;
  placeholder?: string;
  autoComplete?: string;
  inputMode?: "text" | "numeric" | "decimal" | "tel" | "email" | "search" | "url" | "none";
  endAdornment?: ReactNode;
  startAdornment?: ReactNode;
}

/** Resolve the RHF control from props or context. */
export function useFieldControl<T extends FieldValues>(
  control: Control<T> | undefined,
): Control<T> {
  const ctx = useFormContext<T>() as ReturnType<typeof useFormContext<T>> | null;
  const resolved = control ?? ctx?.control;
  if (!resolved) throw new Error("Pass `control` or render inside <FormProvider>");
  return resolved;
}

/** Single- or multi-line text, wired to react-hook-form. Values are kept exactly as typed (D14); trim on submit. */
export function TextField<T extends FieldValues>(props: TextFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const error = fieldState.error?.message;
  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <OutlinedInput
          id={a11y.id}
          name={field.name}
          value={(field.value as string | null | undefined) ?? ""}
          onChange={field.onChange}
          onBlur={field.onBlur}
          inputRef={field.ref}
          type={props.type ?? "text"}
          multiline={props.multiline}
          rows={props.rows}
          disabled={props.disabled}
          placeholder={props.placeholder}
          autoComplete={props.autoComplete}
          error={Boolean(error)}
          endAdornment={props.endAdornment}
          startAdornment={props.startAdornment}
          fullWidth
          inputProps={{
            maxLength: props.maxLength,
            inputMode: props.inputMode,
            "aria-describedby": a11y["aria-describedby"],
            "aria-invalid": a11y["aria-invalid"],
            "aria-required": a11y["aria-required"],
          }}
        />
      )}
    </FieldShell>
  );
}
