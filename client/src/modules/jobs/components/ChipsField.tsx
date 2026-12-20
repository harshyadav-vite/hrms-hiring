import { Autocomplete, Chip, OutlinedInput } from "@mui/material";
import { useController, type FieldValues, type Path } from "react-hook-form";
import { FieldShell } from "@/shared/components/fields";
import { useFieldControl, type BaseFieldProps } from "@/shared/components/fields/TextField";

export interface ChipsFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  placeholder?: string;
  /** Suggested values (the server's answer to the last `onSearch`). Free typing still works. */
  suggestions?: readonly string[];
  /** Called with what the user has typed so far; the caller debounces and fetches suggestions. */
  onSearch?: (text: string) => void;
  /** When given, a chip for which this returns true carries a quiet "new" marker. */
  isNew?: (value: string) => boolean;
}

/** Free-text tags (skills): type and press Enter, or pick a suggestion. The value is the list of strings. */
export function ChipsField<T extends FieldValues>(props: ChipsFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name as Path<T>, control });
  const value = (field.value as string[] | undefined) ?? [];
  const error = fieldState.error?.message;
  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <Autocomplete<string, true, false, true>
          multiple
          freeSolo
          autoSelect
          id={a11y.id}
          options={props.suggestions ?? []}
          filterSelectedOptions
          value={value}
          onInputChange={(_e, text, reason) => {
            // "reset" (after a pick) and "clear" empty the box: drop the stale suggestions too
            if (reason === "input" || reason === "reset" || reason === "clear") props.onSearch?.(text);
          }}
          renderValue={
            props.isNew
              ? (chips, getItemProps) =>
                  chips.map((chip, index) => {
                    const { key, ...itemProps } = getItemProps({ index });
                    return (
                      <Chip
                        key={key}
                        {...itemProps}
                        size="small"
                        label={
                          <>
                            {chip}
                            {props.isNew?.(chip) ? (
                              <span className="ml-1 text-[10px] font-normal uppercase tracking-wide text-ink-3">
                                new
                              </span>
                            ) : null}
                          </>
                        }
                      />
                    );
                  })
              : undefined
          }
          disabled={props.disabled}
          onChange={(_e, next) => {
            const cleaned: string[] = [];
            for (const item of next) {
              const text = item.replace(/\s+/g, " ").trim();
              if (text && !cleaned.some((c) => c.toLowerCase() === text.toLowerCase())) cleaned.push(text);
            }
            field.onChange(cleaned);
          }}
          onBlur={field.onBlur}
          renderInput={(params) => (
            <OutlinedInput
              ref={params.slotProps.input.ref}
              inputRef={field.ref}
              error={Boolean(error)}
              fullWidth
              placeholder={value.length === 0 ? props.placeholder : undefined}
              startAdornment={params.slotProps.input.startAdornment}
              endAdornment={params.slotProps.input.endAdornment}
              inputProps={{
                ...params.slotProps.htmlInput,
                "aria-describedby": a11y["aria-describedby"],
                "aria-invalid": a11y["aria-invalid"],
                "aria-required": a11y["aria-required"],
              }}
              className={params.slotProps.input.className}
              onMouseDown={params.slotProps.input.onMouseDown}
            />
          )}
        />
      )}
    </FieldShell>
  );
}
