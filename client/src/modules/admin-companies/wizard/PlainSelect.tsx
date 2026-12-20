import { NativeSelect, OutlinedInput } from "@mui/material";
import { FieldShell } from "@/shared/components/fields";

export interface PlainOption {
  value: string;
  label: string;
}

interface Props {
  label: string;
  value: string;
  onChange(value: string): void;
  options: readonly PlainOption[];
  placeholder?: string;
  hint?: string;
  error?: string | undefined;
  required?: boolean;
  disabled?: boolean;
  className?: string;
}

/** A labelled native select that is not tied to react-hook-form (steps 3 and 4 keep plain state). */
export function PlainSelect(props: Props) {
  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint}
      error={props.error}
      className={props.className}
    >
      {(a11y) => (
        <NativeSelect
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
          disabled={props.disabled}
          error={Boolean(props.error)}
          fullWidth
          input={<OutlinedInput />}
          inputProps={{
            id: a11y.id,
            "aria-describedby": a11y["aria-describedby"],
            "aria-invalid": a11y["aria-invalid"],
            "aria-required": a11y["aria-required"],
          }}
        >
          {props.placeholder !== undefined ? <option value="">{props.placeholder}</option> : null}
          {props.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
      )}
    </FieldShell>
  );
}
