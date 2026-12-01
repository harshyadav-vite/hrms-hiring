import { OutlinedInput } from "@mui/material";
import { useController, type FieldValues } from "react-hook-form";
import { FieldShell } from "./FieldShell";
import { formatTimeText, parseTimeText } from "./parsers";
import { useFieldControl, type BaseFieldProps } from "./TextField";
import { useTextBacked } from "./useTextBacked";

/**
 * 12-hour time: type "2:30 pm", "02:30PM" or "14:30"; it is shown as "02:30 PM". The form value is the
 * 24-hour "HH:mm" string, or "" while empty or incomplete (AS-50).
 */
export function TimeField<T extends FieldValues>(props: BaseFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const backed = useTextBacked<string>({
    value: (field.value as string | null | undefined) ?? "",
    emit: field.onChange,
    onBlur: field.onBlur,
    format: formatTimeText,
    parse: parseTimeText,
    empty: "",
    invalidMessage: "Enter a time such as 02:30 PM",
  });
  const error = backed.localError ?? fieldState.error?.message;
  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint ?? "Example: 02:30 PM"}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <OutlinedInput
          id={a11y.id}
          name={field.name}
          value={backed.text}
          onChange={(e) => backed.onTextChange(e.target.value)}
          onBlur={backed.onTextBlur}
          inputRef={field.ref}
          disabled={props.disabled}
          placeholder="hh:mm AM"
          error={Boolean(error)}
          fullWidth
          inputProps={{
            autoComplete: "off",
            maxLength: 8,
            "aria-describedby": a11y["aria-describedby"],
            "aria-invalid": a11y["aria-invalid"],
            "aria-required": a11y["aria-required"],
          }}
        />
      )}
    </FieldShell>
  );
}
