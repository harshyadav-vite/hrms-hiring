import { OutlinedInput } from "@mui/material";
import { useId, useRef } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { contrastRatio, readableOn } from "@/theme/contrast";
import { FieldShell } from "./FieldShell";
import { useFieldControl, type BaseFieldProps } from "./TextField";

const HEX = /^#[0-9A-Fa-f]{6}$/;
const WHITE = "#FFFFFF";
const BLACK = "#111827";
/** WCAG AA for normal-size text. */
const MIN_CONTRAST = 4.5;

export type ColourFieldProps<T extends FieldValues> = BaseFieldProps<T>;

/**
 * A colour as a six-digit hex (`#1B2A4A`): the usual text box with a native colour swatch at its
 * start, both bound to the same react-hook-form value.
 *
 * - Picking in the swatch writes an upper-case hex into the text box.
 * - Typing a valid hex (stored upper-case, spaces dropped) moves the swatch; while the text is not a valid hex the swatch stays on the
 *   last valid colour and the form's own validation message shows (put the hex regex in the zod
 *   schema: this component does not validate).
 * - The swatch is a real `<input type="color">`: in the tab order, named "Pick <label>", opened
 *   with Enter or Space by the browser.
 * - Under the field it says which text colour (white or dark) reads better on the colour and the
 *   contrast ratio, and warns when even the better one is under 4.5:1.
 *
 * Used by Company branding; the new-company wizard reuses it as is:
 * `<ColourField control={form.control} name="primary" label="Primary colour" required />`.
 */
export function ColourField<T extends FieldValues>(props: ColourFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const error = fieldState.error?.message;
  const id = useId();
  const contrastId = `${id}-contrast`;

  const text = ((field.value as string | null | undefined) ?? "").trim();
  const lastValid = useRef(WHITE);
  const valid = HEX.test(text);
  if (valid) lastValid.current = text;
  // <input type="color"> only accepts lower-case #rrggbb.
  const swatchValue = lastValid.current.toLowerCase();

  const better = valid ? readableOn(text, WHITE, BLACK) : null;
  const ratio = valid && better ? contrastRatio(better, text) : 0;

  return (
    <div className={props.className ?? "flex flex-col gap-1"}>
      <FieldShell
        label={props.label}
        required={props.required}
        hint={props.hint}
        error={error}
        id={id}
        className="flex flex-col gap-1"
      >
        {(a11y) => (
          <OutlinedInput
            id={a11y.id}
            name={field.name}
            value={(field.value as string | null | undefined) ?? ""}
            // Pasted spaces are dropped and the hex is stored upper-case, like a picked colour.
            onChange={(e) => field.onChange(e.target.value.trim().toUpperCase().slice(0, 7))}
            onBlur={field.onBlur}
            inputRef={field.ref}
            disabled={props.disabled}
            error={Boolean(error)}
            fullWidth
            autoComplete="off"
            spellCheck={false}
            inputProps={{
              "aria-describedby":
                [a11y["aria-describedby"], valid ? contrastId : null].filter(Boolean).join(" ") ||
                undefined,
              "aria-invalid": a11y["aria-invalid"],
              "aria-required": a11y["aria-required"],
            }}
            startAdornment={
              <input
                type="color"
                aria-label={`Pick ${props.label.toLowerCase()}`}
                value={swatchValue}
                disabled={props.disabled}
                onChange={(e) => field.onChange(e.target.value.toUpperCase())}
                className="mr-2 h-8 w-9 shrink-0 cursor-pointer rounded border border-line bg-transparent p-0.5"
              />
            }
          />
        )}
      </FieldShell>
      <p id={contrastId} aria-live="polite" className="m-0 text-xs text-ink-2">
        {valid && better ? (
          <>
            Text on this colour: {better === WHITE ? "white" : "dark"}, contrast {ratio.toFixed(1)}
            :1
            {ratio < MIN_CONTRAST
              ? ". Too low to read comfortably (aim for 4.5:1 or more): choose a darker or lighter colour."
              : "."}
          </>
        ) : null}
      </p>
    </div>
  );
}
