import { FormHelperText, FormLabel, InputAdornment, OutlinedInput } from "@mui/material";
import { useId, useState } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { normalizeExperience, type Experience } from "./parsers";
import { useFieldControl, type BaseFieldProps } from "./TextField";

export type { Experience };

function digitsOnly(text: string): string {
  return text.replace(/\D/g, "").slice(0, 2);
}

/**
 * Experience as years + months (D09). The form value is `{ years, months }` (months 0-11; 14 months
 * becomes 1 year 2 months when you leave the box) or null when both boxes are empty (AS-50).
 */
export function ExperienceField<T extends FieldValues>(props: BaseFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const value = (field.value as Experience | null | undefined) ?? null;
  const [years, setYears] = useState(value ? String(value.years) : "");
  const [months, setMonths] = useState(value ? String(value.months) : "");
  const base = useId();
  const error = fieldState.error?.message;
  const hintId = `${base}-hint`;
  const errorId = `${base}-error`;
  const describedBy = [error ? errorId : null, hintId].filter(Boolean).join(" ");

  const emit = (y: string, m: string) => {
    if (y === "" && m === "") field.onChange(null);
    else field.onChange(normalizeExperience(Number(y || 0), Number(m || 0)));
  };

  const box = (kind: "years" | "months") => {
    const text = kind === "years" ? years : months;
    return (
      <OutlinedInput
        id={`${base}-${kind}`}
        name={`${field.name}.${kind}`}
        value={text}
        inputRef={kind === "years" ? field.ref : undefined}
        disabled={props.disabled}
        error={Boolean(error)}
        sx={{ width: 120 }}
        endAdornment={<InputAdornment position="end">{kind}</InputAdornment>}
        onChange={(e) => {
          const next = digitsOnly(e.target.value);
          if (kind === "years") {
            setYears(next);
            emit(next, months);
          } else {
            setMonths(next);
            emit(years, next);
          }
        }}
        onBlur={() => {
          // Only the carry is applied on blur (14 months -> +1 year, 2 months); an empty box stays empty.
          if (months !== "" && Number(months) >= 12) {
            const n = normalizeExperience(Number(years || 0), Number(months));
            setYears(String(n.years));
            setMonths(String(n.months));
          }
          field.onBlur();
        }}
        inputProps={{
          inputMode: "numeric",
          autoComplete: "off",
          "aria-label": `${props.label}, ${kind}`,
          "aria-describedby": describedBy,
          "aria-invalid": Boolean(error),
          "aria-required": props.required ? true : undefined,
        }}
      />
    );
  };

  return (
    <fieldset className={props.className ?? "m-0 flex min-w-0 flex-col gap-1 border-0 p-0"}>
      <FormLabel component="legend" error={Boolean(error)}>
        {props.label}
        {props.required ? (
          <>
            <span aria-hidden="true" className="ml-0.5 text-danger">
              *
            </span>
            <span className="sr-only"> (required)</span>
          </>
        ) : null}
      </FormLabel>
      <div className="flex items-center gap-2">
        {box("years")}
        {box("months")}
      </div>
      <FormHelperText id={hintId}>{props.hint ?? "Years and months"}</FormHelperText>
      {error ? (
        <FormHelperText id={errorId} error>
          {error}
        </FormHelperText>
      ) : null}
    </fieldset>
  );
}
