import { Autocomplete, OutlinedInput } from "@mui/material";
import { useController, type FieldValues, type Path } from "react-hook-form";
import { FieldShell } from "@/shared/components/fields";
import { useFieldControl, type BaseFieldProps } from "@/shared/components/fields/TextField";

export interface PickOption {
  id: string;
  label: string;
}

export interface MultiSelectProps<T extends FieldValues> extends BaseFieldProps<T> {
  options: readonly PickOption[];
  loading?: boolean;
  placeholder?: string;
}

/** Pick several rows from a list, bound to react-hook-form; the value is the list of ids. */
export function MultiSelect<T extends FieldValues>(props: MultiSelectProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name as Path<T>, control });
  const ids = (field.value as string[] | undefined) ?? [];
  const byId = new Map(props.options.map((o) => [o.id, o]));
  // A chosen id the list no longer offers (an inactive location) still shows, by id.
  const value: PickOption[] = ids.map((id) => byId.get(id) ?? { id, label: id });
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
        <Autocomplete<PickOption, true>
          multiple
          disableCloseOnSelect
          id={a11y.id}
          options={[...props.options]}
          value={value}
          loading={props.loading}
          disabled={props.disabled}
          getOptionLabel={(o) => o.label}
          isOptionEqualToValue={(a, b) => a.id === b.id}
          onChange={(_e, next) => field.onChange(next.map((o) => o.id))}
          onBlur={field.onBlur}
          renderInput={(params) => (
            <OutlinedInput
              ref={params.slotProps.input.ref}
              inputRef={field.ref}
              error={Boolean(error)}
              fullWidth
              placeholder={ids.length === 0 ? props.placeholder : undefined}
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
