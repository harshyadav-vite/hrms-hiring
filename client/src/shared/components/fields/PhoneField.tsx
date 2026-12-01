import { NativeSelect, OutlinedInput } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { FieldShell } from "./FieldShell";
import { DEFAULT_DIAL_CODE, DIAL_CODES, parsePhone, splitE164 } from "./parsers";
import { useFieldControl, type BaseFieldProps } from "./TextField";

/**
 * Phone number with a country-code list (+91 first) and the national number. The form value is E.164
 * ("+919876543210") or "" while empty or incomplete. Typing a full "+44 ..." number in the number box
 * switches the code. The browser check is light; the server validates properly (CONTRACTS 12.3).
 */
export function PhoneField<T extends FieldValues>(props: BaseFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const value = (field.value as string | null | undefined) ?? "";
  const initial = splitE164(value);
  const [code, setCode] = useState(initial.code);
  const [national, setNational] = useState(initial.national);
  const [localError, setLocalError] = useState<string | null>(null);
  const lastEmitted = useRef(value);

  useEffect(() => {
    if (value !== lastEmitted.current) {
      lastEmitted.current = value;
      const s = splitE164(value);
      setCode(s.code);
      setNational(s.national);
      setLocalError(null);
    }
  }, [value]);

  const emit = (nextCode: string, text: string) => {
    const parsed = parsePhone(nextCode, text);
    const out = parsed.kind === "ok" ? parsed.value : "";
    lastEmitted.current = out;
    field.onChange(out);
    return parsed;
  };

  const error = localError ?? fieldState.error?.message;
  const codes = DIAL_CODES.some((d) => d.code === code)
    ? DIAL_CODES
    : [...DIAL_CODES, { code, country: "Other" }];

  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint ?? "Country code, then the number. India (+91) needs 10 digits."}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <div className="flex gap-2">
          <NativeSelect
            value={code}
            disabled={props.disabled}
            onChange={(e) => {
              setCode(e.target.value);
              emit(e.target.value, national);
              setLocalError(null);
            }}
            inputProps={{ "aria-label": `${props.label} country code` }}
            sx={{ width: 150, flexShrink: 0 }}
            input={<OutlinedInput />}
          >
            {codes.map((d) => (
              <option key={d.code} value={d.code}>
                {d.code} {d.country}
              </option>
            ))}
          </NativeSelect>
          <OutlinedInput
            id={a11y.id}
            name={field.name}
            value={national}
            inputRef={field.ref}
            disabled={props.disabled}
            error={Boolean(error)}
            fullWidth
            placeholder={code === DEFAULT_DIAL_CODE ? "98765 43210" : "Phone number"}
            onChange={(e) => {
              const text = e.target.value;
              setNational(text);
              const parsed = emit(code, text);
              if (parsed.kind === "ok" && text.trim().startsWith("+")) {
                // a full international number was typed: move the code into the list
                const s = splitE164(parsed.value);
                setCode(s.code);
                setNational(s.national);
              }
              if (parsed.kind !== "invalid") setLocalError(null);
            }}
            onBlur={() => {
              const parsed = parsePhone(code, national);
              setLocalError(
                parsed.kind === "invalid"
                  ? "Enter a valid phone number for the chosen country"
                  : null,
              );
              field.onBlur();
            }}
            inputProps={{
              type: "tel",
              inputMode: "tel",
              autoComplete: "tel-national",
              "aria-describedby": a11y["aria-describedby"],
              "aria-invalid": a11y["aria-invalid"],
              "aria-required": a11y["aria-required"],
            }}
          />
        </div>
      )}
    </FieldShell>
  );
}
