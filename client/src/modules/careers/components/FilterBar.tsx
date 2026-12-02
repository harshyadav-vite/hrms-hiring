import { FormLabel, NativeSelect, OutlinedInput } from "@mui/material";
import { useId } from "react";
import type { JobFacets } from "@/api/hooks/careers";

export interface FilterValues {
  department: string;
  location: string;
  employmentType: string;
}

interface FilterBarProps {
  search: string;
  onSearch(value: string): void;
  values: FilterValues;
  onChange(name: keyof FilterValues, value: string): void;
  facets: JobFacets | undefined;
  onClear?: (() => void) | undefined;
}

// 44 px tall, 16 px text: comfortable to tap, and iOS does not zoom into the field.
const CONTROL_SX = { minHeight: 44, fontSize: "1rem", width: "100%" } as const;

function FilterSelect(props: {
  label: string;
  allLabel: string;
  value: string;
  options: { id: string; name: string }[];
  onChange(value: string): void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <FormLabel component="label" htmlFor={id} sx={{ fontSize: "0.9375rem" }}>
        {props.label}
      </FormLabel>
      <NativeSelect
        input={<OutlinedInput />}
        sx={CONTROL_SX}
        inputProps={{ id }}
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
      >
        <option value="">{props.allLabel}</option>
        {props.options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.name}
          </option>
        ))}
      </NativeSelect>
    </div>
  );
}

/** Search box and three filters. Native selects: best on a phone and for assistive technology. */
export function FilterBar({ search, onSearch, values, onChange, facets, onClear }: FilterBarProps) {
  const searchId = useId();
  return (
    <form
      role="search"
      aria-label="Search and filter jobs"
      className="mb-4 flex flex-col gap-3 rounded-lg border border-line bg-surface p-3"
      onSubmit={(e) => e.preventDefault()}
    >
      <div className="flex flex-col gap-1">
        <FormLabel component="label" htmlFor={searchId} sx={{ fontSize: "0.9375rem" }}>
          Search jobs
        </FormLabel>
        <OutlinedInput
          sx={CONTROL_SX}
          inputProps={{ id: searchId, maxLength: 100, autoComplete: "off", enterKeyHint: "search" }}
          type="search"
          value={search}
          placeholder="Job title, skill or place"
          onChange={(e) => onSearch(e.target.value)}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <FilterSelect
          label="Department"
          allLabel="All departments"
          value={values.department}
          options={facets?.departments ?? []}
          onChange={(v) => onChange("department", v)}
        />
        <FilterSelect
          label="Location"
          allLabel="All locations"
          value={values.location}
          options={facets?.locations ?? []}
          onChange={(v) => onChange("location", v)}
        />
        <FilterSelect
          label="Employment type"
          allLabel="All types"
          value={values.employmentType}
          options={facets?.employmentTypes ?? []}
          onChange={(v) => onChange("employmentType", v)}
        />
      </div>
      {onClear ? (
        <div>
          <button
            type="button"
            onClick={onClear}
            className="min-h-11 cursor-pointer border-0 bg-transparent px-1 text-base font-semibold text-brand-text underline"
          >
            Clear search and filters
          </button>
        </div>
      ) : null}
    </form>
  );
}
