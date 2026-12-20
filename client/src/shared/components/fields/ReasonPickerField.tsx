import { type FieldValues, useController } from "react-hook-form";
import { ReasonPicker } from "./ReasonPicker";
import { useFieldControl, type BaseFieldProps } from "./TextField";

export interface ReasonPickerFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  /** Active labels of the reason list; empty or missing gives a plain text box. */
  options?: readonly string[] | undefined;
  maxLength?: number;
  rows?: number;
}

/** `ReasonPicker` wired to react-hook-form: the field value is the final reason text. */
export function ReasonPickerField<T extends FieldValues>(props: ReasonPickerFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  return (
    <ReasonPicker
      label={props.label}
      options={props.options}
      value={(field.value as string | null | undefined) ?? ""}
      onChange={field.onChange}
      onBlur={field.onBlur}
      inputRef={field.ref}
      required={props.required}
      disabled={props.disabled}
      error={fieldState.error?.message ?? null}
      {...(props.hint ? { hint: props.hint } : {})}
      {...(props.maxLength ? { maxLength: props.maxLength } : {})}
      {...(props.rows ? { rows: props.rows } : {})}
    />
  );
}
