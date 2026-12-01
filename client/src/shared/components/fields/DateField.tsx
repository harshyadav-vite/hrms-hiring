import { IconButton, InputAdornment, OutlinedInput } from "@mui/material";
import { useRef } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { Icon } from "@/shared/components/feedback/Icon";
import { FieldShell } from "./FieldShell";
import { formatDateText, parseDateText } from "./parsers";
import { useFieldControl, type BaseFieldProps } from "./TextField";
import { useTextBacked } from "./useTextBacked";

export interface DateFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  /** ISO "YYYY-MM-DD" bounds for the calendar picker. */
  min?: string;
  max?: string;
}

/**
 * Type a date as DD-MM-YYYY (also 30/11/2026 or 30.11.2026) or pick it from the calendar. The form
 * value is the ISO date "YYYY-MM-DD", or "" while empty or incomplete.
 */
export function DateField<T extends FieldValues>(props: DateFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const picker = useRef<HTMLInputElement>(null);
  const backed = useTextBacked<string>({
    value: (field.value as string | null | undefined) ?? "",
    emit: field.onChange,
    onBlur: field.onBlur,
    format: formatDateText,
    parse: parseDateText,
    empty: "",
    invalidMessage: "Enter a real date as DD-MM-YYYY, for example 30-11-2026",
  });
  const error = backed.localError ?? fieldState.error?.message;

  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint ?? "DD-MM-YYYY"}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <>
          <OutlinedInput
            id={a11y.id}
            name={field.name}
            value={backed.text}
            onChange={(e) => backed.onTextChange(e.target.value)}
            onBlur={backed.onTextBlur}
            inputRef={field.ref}
            disabled={props.disabled}
            placeholder="DD-MM-YYYY"
            error={Boolean(error)}
            fullWidth
            inputProps={{
              inputMode: "numeric",
              autoComplete: "off",
              maxLength: 10,
              "aria-describedby": a11y["aria-describedby"],
              "aria-invalid": a11y["aria-invalid"],
              "aria-required": a11y["aria-required"],
            }}
            endAdornment={
              <InputAdornment position="end">
                <IconButton
                  edge="end"
                  disabled={props.disabled}
                  aria-label={`Open calendar for ${props.label}`}
                  onClick={() => picker.current?.showPicker?.()}
                >
                  <Icon name="CalendarDays" decorative size={16} />
                </IconButton>
                {/* Native picker only; the text box above is the field. Hidden from assistive tech. */}
                <input
                  ref={picker}
                  type="date"
                  tabIndex={-1}
                  aria-hidden="true"
                  min={props.min}
                  max={props.max}
                  value={(field.value as string | null | undefined) ?? ""}
                  onChange={(e) => backed.setValue(e.target.value)}
                  style={{
                    position: "absolute",
                    opacity: 0,
                    pointerEvents: "none",
                    width: 0,
                    height: 0,
                  }}
                />
              </InputAdornment>
            }
          />
        </>
      )}
    </FieldShell>
  );
}
