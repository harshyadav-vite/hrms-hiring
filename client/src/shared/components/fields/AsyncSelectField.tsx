import { Autocomplete, CircularProgress, OutlinedInput } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useController, type FieldValues } from "react-hook-form";
import { api } from "@/api/client";
import { FieldShell } from "./FieldShell";
import { useFieldControl, type BaseFieldProps } from "./TextField";

type Row = Record<string, unknown>;

export interface AsyncSelectFieldProps<T extends FieldValues> extends BaseFieldProps<T> {
  /** API path (relative to /api/v1), e.g. cpath(company, "/masters/departments"). Called with `?search=&pageSize=25`. */
  endpoint: string;
  /** Which property is stored in the form (default "id") and which is shown (default "name"). */
  valueKey?: string;
  labelKey?: string;
  /** Label for the current value when the form starts with one (an edit form), before any search. */
  selectedLabel?: string;
  /** Extra query params, e.g. { status: "active" }. */
  params?: Record<string, string>;
}

function rowsOf(data: unknown): Row[] {
  if (Array.isArray(data)) return data as Row[];
  const results = (data as { results?: unknown } | null)?.results;
  return Array.isArray(results) ? (results as Row[]) : [];
}

/** AS-43/45: "/c/vdtc/masters/departments" -> domain "masters", company "vdtc"; "/x/y" -> domain "x", company "global". */
function keyParts(endpoint: string): { domain: string; company: string } {
  const m = /^\/c\/([^/]+)\/([^/?]+)/.exec(endpoint);
  if (m) return { company: m[1] ?? "global", domain: m[2] ?? "lookup" };
  return { company: "global", domain: /^\/?([^/?]+)/.exec(endpoint)?.[1] ?? "lookup" };
}

function useDebounced<V>(v: V, ms: number): V {
  const [d, setD] = useState(v);
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms);
    return () => clearTimeout(t);
  }, [v, ms]);
  return d;
}

/** A searchable list loaded from the server as you type (relation pickers, masters). The value is the chosen row's id. */
export function AsyncSelectField<T extends FieldValues>(props: AsyncSelectFieldProps<T>) {
  const control = useFieldControl(props.control);
  const { field, fieldState } = useController({ name: props.name, control });
  const valueKey = props.valueKey ?? "id";
  const labelKey = props.labelKey ?? "name";
  const value = (field.value as string | null | undefined) ?? "";
  const [input, setInput] = useState("");
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<Row | null>(
    value ? { [valueKey]: value, [labelKey]: props.selectedLabel ?? value } : null,
  );
  const search = useDebounced(input, 250);
  const { domain, company } = keyParts(props.endpoint);
  const query = useQuery({
    queryKey: [domain, company, "relation", props.endpoint, { ...props.params, search }],
    queryFn: async ({ signal }) =>
      rowsOf(
        (
          await api.get<unknown>(props.endpoint, {
            params: { ...props.params, search, pageSize: 25 },
            signal,
          })
        ).data,
      ),
    enabled: open,
    staleTime: 30_000,
  });
  const options = query.data ?? [];
  const label = (r: Row) => String(r[labelKey] ?? r[valueKey] ?? "");
  const error = fieldState.error?.message;

  // A reset to empty from outside clears the shown choice.
  useEffect(() => {
    if (value === "") setChosen(null);
  }, [value]);

  return (
    <FieldShell
      label={props.label}
      required={props.required}
      hint={props.hint}
      error={error}
      className={props.className}
    >
      {(a11y) => (
        <Autocomplete<Row>
          id={a11y.id}
          options={options}
          value={chosen}
          open={open}
          onOpen={() => setOpen(true)}
          onClose={() => setOpen(false)}
          disabled={props.disabled}
          loading={query.isFetching}
          filterOptions={(o) => o}
          getOptionLabel={label}
          isOptionEqualToValue={(a, b) => a[valueKey] === b[valueKey]}
          getOptionKey={(r) => String(r[valueKey])}
          onChange={(_e, next) => {
            setChosen(next);
            field.onChange(next ? String(next[valueKey]) : "");
          }}
          onInputChange={(_e, text, reason) => {
            if (reason === "input") setInput(text);
            if (reason === "clear") setInput("");
          }}
          onBlur={field.onBlur}
          noOptionsText={
            query.isError ? "Could not load the list" : input ? "No matches" : "Type to search"
          }
          loadingText="Searching…"
          renderInput={(params) => (
            <OutlinedInput
              ref={params.slotProps.input.ref}
              className={params.slotProps.input.className}
              onMouseDown={params.slotProps.input.onMouseDown}
              fullWidth
              error={Boolean(error)}
              inputRef={field.ref}
              endAdornment={
                <>
                  {query.isFetching ? <CircularProgress size={14} aria-hidden="true" /> : null}
                  {params.slotProps.input.endAdornment}
                </>
              }
              inputProps={{
                ...params.slotProps.htmlInput,
                "aria-describedby": a11y["aria-describedby"],
                "aria-invalid": a11y["aria-invalid"],
                "aria-required": a11y["aria-required"],
              }}
            />
          )}
        />
      )}
    </FieldShell>
  );
}
