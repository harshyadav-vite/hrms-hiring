import { Autocomplete, OutlinedInput } from "@mui/material";
import { useController, type FieldValues, type Path } from "react-hook-form";
import { FieldShell } from "@/shared/components/fields";
import { useFieldControl, type BaseFieldProps } from "@/shared/components/fields/TextField";

/** Free-text tags (skills): type and press Enter. The value is the list of strings. */
export function ChipsField<T extends FieldValues>(
  props: BaseFieldProps<T> & { placeholder?: string },
) {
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
          options={[]}
          value={value}
          disabled={props.disabled}
          onChange={(_e, next) => {
            const cleaned: string[] = [];
            for (const item of next) {
              const text = item.replace(/\s+/g, " ").trim();
              if (text && !cleaned.some((c) => c.toLowerCase() === text.toLowerCase()))
                cleaned.push(text);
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
