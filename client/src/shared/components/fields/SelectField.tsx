import { NativeSelect, OutlinedInput } from "@mui/material";
import { useController, type FieldValues } from "react-hook-form";
import { FieldShell } from "./FieldShell";
import { useFieldControl, type BaseFieldProps } from "./TextField";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  options: readonly SelectOption[];
  /** Text of the empty first option. Default "Select…". */
  placeholder?: string;
}

/** A native select (fast from the keyboard: type to jump, arrows to move). The value is the option's `value`. */
export function SelectField<T extends FieldValues>(props: SelectFieldProps<T>) {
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
        <NativeSelect
          value={(field.value as string | null | undefined) ?? ""}
          onChange={(e) => field.onChange(e.target.value)}
          onBlur={field.onBlur}
          inputRef={field.ref}
          disabled={props.disabled}
          error={Boolean(error)}
          fullWidth
          input={<OutlinedInput name={field.name} />}
          inputProps={{
            id: a11y.id,
            "aria-describedby": a11y["aria-describedby"],
            "aria-invalid": a11y["aria-invalid"],
            "aria-required": a11y["aria-required"],
          }}
        >
          <option value="">{props.placeholder ?? "Select…"}</option>
          {props.options.map((o) => (
            <option key={o.value} value={o.value} disabled={o.disabled}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
      )}
    </FieldShell>
  );
}
