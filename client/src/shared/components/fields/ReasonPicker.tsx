import { FormHelperText, FormLabel, NativeSelect, OutlinedInput } from "@mui/material";
import { useId, useState, type Ref } from "react";

/** The longest reason any screen or the server accepts (stored as a text snapshot). */
export const REASON_TEXT_MAX = 500;

// Select values are option positions ("0", "1", ...) or this word: a label can never collide with it.
const OTHER = "other";

export interface ReasonPickerProps {
  /** Visible label of the whole control. */
  label: string;
  /** Active labels of the reason list for this place. Empty or missing: a plain text box, as before. */
  options?: readonly string[];
  /** The final reason text (a list label or what was typed). */
  value: string;
  onChange(value: string): void;
  /** Default 500. Typing stops here; the server answers 400 above it. */
  maxLength?: number;
  required?: boolean;
  /** Error text shown under the control. */
  error?: string | null;
  disabled?: boolean;
  rows?: number;
  /** Help text under the control. */
  hint?: string;
  /** Ref of the first focusable control (the select, or the text box when there is no list). */
  inputRef?: Ref<HTMLElement>;
  /** Called on blur of the text box or the select. */
  onBlur?(): void;
}

/**
 * Pick a reason from a list or choose "Other (type it)" and write one. The value is always the text
 * that will be stored: consumers keep a snapshot, so a later rename of the list changes nothing.
 * With no options the control is only the text box. Labels are rendered as text, never as HTML.
 */
export function ReasonPicker({
  label,
  options = [],
  value,
  onChange,
  maxLength = REASON_TEXT_MAX,
  required,
  error,
  disabled,
  rows = 3,
  hint,
  inputRef,
  onBlur,
}: ReasonPickerProps) {
  const id = useId();
  const hasList = options.length > 0;
  // "Other" was chosen, or the text is not on the list (typed before the list arrived, a draft, an
  // edit). Derived on every render so a list that loads late never hides text already typed.
  const [pickedOther, setPickedOther] = useState(false);
  const other = pickedOther || (value !== "" && !options.includes(value));
  const showText = !hasList || other;
  const position = options.indexOf(value);
  const selectValue = other ? OTHER : position >= 0 ? String(position) : "";
  const errId = `${id}-err`;
  const countId = `${id}-count`;
  const describedBy = [error ? errId : null, showText ? countId : null].filter(Boolean).join(" ");

  return (
    <div className="flex flex-col gap-1">
      {hasList ? (
        <>
          <FormLabel htmlFor={`${id}-select`} component="label" error={Boolean(error) && !other}>
            {label}
            {required ? <span className="sr-only"> (required)</span> : null}
          </FormLabel>
          <NativeSelect
            value={selectValue}
            disabled={disabled}
            fullWidth
            error={Boolean(error) && !other}
            input={<OutlinedInput inputRef={inputRef as Ref<HTMLSelectElement>} />}
            onBlur={onBlur}
            inputProps={{
              id: `${id}-select`,
              "aria-invalid": Boolean(error) && !other,
              "aria-required": required || undefined,
              "aria-describedby": !other && error ? errId : undefined,
            }}
            onChange={(e) => {
              const next = e.target.value;
              if (next === OTHER) {
                setPickedOther(true);
                onChange("");
              } else {
                setPickedOther(false);
                onChange(next === "" ? "" : (options[Number(next)] ?? ""));
              }
            }}
          >
            <option value="">Select a reason…</option>
            {options.map((o, i) => (
              <option key={o} value={String(i)}>
                {o}
              </option>
            ))}
            <option value={OTHER}>Other (type it)</option>
          </NativeSelect>
        </>
      ) : null}
      {showText ? (
        <>
          <FormLabel
            htmlFor={`${id}-text`}
            component="label"
            error={Boolean(error)}
            className={hasList ? "mt-2" : undefined}
          >
            {hasList ? "Your reason" : label}
            {required ? <span className="sr-only"> (required)</span> : null}
          </FormLabel>
          <OutlinedInput
            id={`${id}-text`}
            multiline
            minRows={rows}
            fullWidth
            value={value}
            disabled={disabled}
            error={Boolean(error)}
            onChange={(e) => onChange(e.target.value)}
            onBlur={onBlur}
            inputRef={hasList ? undefined : inputRef}
            inputProps={{
              maxLength,
              "aria-invalid": Boolean(error),
              "aria-required": required || undefined,
              "aria-describedby": describedBy || undefined,
            }}
          />
          <FormHelperText id={countId} className="text-right">
            {value.length} / {maxLength}
          </FormHelperText>
        </>
      ) : null}
      {hint ? <FormHelperText id={`${id}-hint`}>{hint}</FormHelperText> : null}
      {error ? (
        <FormHelperText id={errId} error>
          {error}
        </FormHelperText>
      ) : null}
    </div>
  );
}
