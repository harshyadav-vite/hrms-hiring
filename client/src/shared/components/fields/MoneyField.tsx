import { InputAdornment, OutlinedInput } from "@mui/material";
import { useEffect, useState } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { FieldShell } from "./FieldShell";
import { groupIndian, parseMoneyText } from "./parsers";
import { useFieldControl, type BaseFieldProps } from "./TextField";

/**
 * Whole rupees with Indian grouping: shows "6,00,000" when you leave the box, plain digits while you
 * type so the cursor never jumps. The form value is an integer (or null when empty).
 */
export function MoneyField<T extends FieldValues>(props: BaseFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const value = (field.value as number | null | undefined) ?? null;
  const [focused, setFocused] = useState(false);
  const [raw, setRaw] = useState(value === null ? "" : String(value));
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    // external reset / setValue
    if (!focused) setRaw(value === null ? "" : String(value));
  }, [value, focused]);

  const shown = focused ? raw : value === null ? raw : groupIndian(value);
  const error = localError ?? fieldState.error?.message;

  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint ?? "Whole rupees"}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <OutlinedInput
          id={a11y.id}
          name={field.name}
          value={shown}
          onFocus={() => setFocused(true)}
          onChange={(e) => {
            const text = e.target.value;
            setRaw(text);
            const parsed = parseMoneyText(text);
            if (parsed.kind === "ok") {
              field.onChange(parsed.value);
              setLocalError(null);
            } else {
              field.onChange(null);
              if (parsed.kind === "empty") setLocalError(null);
            }
          }}
          onBlur={() => {
            setFocused(false);
            const parsed = parseMoneyText(raw);
            setLocalError(parsed.kind === "invalid" ? "Enter whole rupees, digits only" : null);
            field.onBlur();
          }}
          inputRef={field.ref}
          disabled={props.disabled}
          error={Boolean(error)}
          fullWidth
          startAdornment={<InputAdornment position="start">₹</InputAdornment>}
          inputProps={{
            inputMode: "numeric",
            autoComplete: "off",
            "aria-describedby": a11y["aria-describedby"],
            "aria-invalid": a11y["aria-invalid"],
            "aria-required": a11y["aria-required"],
            style: { textAlign: "right" },
          }}
        />
      )}
    </FieldShell>
  );
}
