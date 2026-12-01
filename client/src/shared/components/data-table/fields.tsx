import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import TextField from "@mui/material/TextField";
import type { ReactNode } from "react";

// Small labelled controls for the grid's popovers, on the app's MUI theme (dense, tokens).

export function LabeledInput({
  label,
  value,
  onChange,
  type = "text",
  inputMode,
  placeholder,
  error,
}: {
  label: string;
  value: string;
  onChange(value: string): void;
  type?: "text" | "number";
  inputMode?: "numeric" | "text";
  placeholder?: string;
  error?: boolean;
}) {
  return (
    <TextField
      fullWidth
      label={label}
      type={type}
      value={value}
      placeholder={placeholder}
      error={error ?? false}
      onChange={(e) => onChange(e.target.value)}
      slotProps={{
        inputLabel: { shrink: true },
        htmlInput: { ...(inputMode ? { inputMode } : {}), "aria-invalid": error ?? false },
      }}
    />
  );
}

export function LabeledSelect({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange(value: string): void;
  children: ReactNode;
}) {
  return (
    <TextField
      select
      fullWidth
      label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      slotProps={{ inputLabel: { shrink: true }, select: { native: true } }}
    >
      {children}
    </TextField>
  );
}

/** A checkbox or radio with its text on the right. */
export function ChoiceRow({
  type,
  checked,
  onChange,
  name,
  children,
}: {
  type: "checkbox" | "radio";
  checked: boolean;
  onChange(checked: boolean): void;
  name?: string;
  children: ReactNode;
}) {
  const control =
    type === "checkbox" ? (
      <Checkbox checked={checked} onChange={(e) => onChange(e.target.checked)} />
    ) : (
      <Radio
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        {...(name ? { name } : {})}
      />
    );
  return <FormControlLabel className="dt-choice" control={control} label={children} />;
}
