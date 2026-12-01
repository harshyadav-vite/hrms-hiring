import Autocomplete from "@mui/material/Autocomplete";
import Popover from "@mui/material/Popover";
import TextField from "@mui/material/TextField";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useState, type ReactNode } from "react";
import { useParams } from "react-router";
import { api } from "@/api/client";
import { useDebounce } from "@/shared/hooks/useDebounce";
import {
  listDomain,
  resolveListPath,
  type ListResponse,
  type ListScope,
} from "@/shared/hooks/useListQuery";
import { formatDate, parseDateInput } from "@/shared/utils/format";
import {
  allFilterParamKeys,
  filterableColumns,
  paramKeysFor,
  type FilterValues,
} from "./filterModel";
import { ChoiceRow, LabeledInput, LabeledSelect } from "./fields";
import type { ColumnDef, FilterDef } from "./types";

export interface RelationOption {
  id: string;
  label: string;
}

interface Props<Row> {
  anchor: HTMLElement | null;
  onClose(): void;
  columns: ColumnDef<Row>[];
  /** Current URL filters. */
  values: FilterValues;
  scope: ListScope;
  company: string | undefined;
  onApply(patch: Record<string, string | null>, labels: Record<string, string>): void;
  labelOf(columnKey: string, id: string): string | undefined;
}

export function FilterPanel<Row>({
  anchor,
  onClose,
  columns,
  values,
  scope,
  company,
  onApply,
  labelOf,
}: Props<Row>) {
  const open = Boolean(anchor);
  const [draft, setDraft] = useState<FilterValues>(values);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [revision, setRevision] = useState(0);
  const headingId = useId();

  // Start from the URL each time the panel opens.
  useEffect(() => {
    if (open) {
      setDraft(values);
      setErrors({});
      setRevision((r) => r + 1);
    }
    // `values` is read only on open; later URL changes while open are not expected.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const fields = useMemo(() => filterableColumns(columns), [columns]);
  const setParam = (k: string, v: string | null) =>
    setDraft((d) => {
      const next = { ...d };
      if (v === null || v === "") delete next[k];
      else next[k] = v;
      return next;
    });

  const apply = () => {
    if (Object.keys(errors).length > 0) return;
    const patch: Record<string, string | null> = {};
    for (const k of allFilterParamKeys(columns)) patch[k] = draft[k] ?? null;
    onApply(patch, labels);
    onClose();
  };
  const clear = () => {
    const patch: Record<string, string | null> = {};
    for (const k of allFilterParamKeys(columns)) patch[k] = null;
    onApply(patch, {});
    onClose();
  };
  const setError = (k: string, msg: string | null) =>
    setErrors((e) => {
      const next = { ...e };
      if (msg) next[k] = msg;
      else delete next[k];
      return next;
    });

  return (
    <Popover
      open={open}
      anchorEl={anchor}
      onClose={onClose}
      anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
      slotProps={{
        paper: {
          className: "dt-theme",
          role: "dialog",
          "aria-labelledby": headingId,
          style: { maxHeight: "70vh" },
        },
      }}
    >
      <form
        className="dt-panel"
        onSubmit={(e) => {
          e.preventDefault();
          apply();
        }}
      >
        <h3 id={headingId} style={{ margin: 0, fontSize: 14 }}>
          Filters
        </h3>
        {fields.map(({ column, def }) => (
          <FilterField
            key={`${column.key}:${revision}`}
            label={column.header}
            columnKey={column.key}
            def={def}
            draft={draft}
            setParam={setParam}
            setError={setError}
            error={paramKeysFor(column.key, def)
              .map((k) => errors[k])
              .find(Boolean)}
            scope={scope}
            company={company}
            labelOf={labelOf}
            onLabels={(l) => setLabels((cur) => ({ ...cur, ...l }))}
          />
        ))}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button type="button" className="dt-btn" onClick={clear}>
            Clear filters
          </button>
          <button
            type="submit"
            className="dt-btn dt-btn--primary"
            disabled={Object.keys(errors).length > 0}
          >
            Apply
          </button>
        </div>
      </form>
    </Popover>
  );
}

interface FieldProps {
  label: string;
  columnKey: string;
  def: FilterDef;
  draft: FilterValues;
  setParam(k: string, v: string | null): void;
  setError(k: string, msg: string | null): void;
  error: string | undefined;
  scope: ListScope;
  company: string | undefined;
  labelOf(columnKey: string, id: string): string | undefined;
  onLabels(l: Record<string, string>): void;
}

function FilterField(p: FieldProps): ReactNode {
  const { label, columnKey: key, def, draft } = p;
  const id = useId();
  switch (def.type) {
    case "text":
      return (
        <LabeledInput
          label={`${label} contains`}
          type="text"
          value={draft[key] ?? ""}
          onChange={(e) => p.setParam(key, e.target.value.trim() ? e.target.value : null)}
        />
      );
    case "enum": {
      const selected = new Set((draft[key] ?? "").split(",").filter(Boolean));
      return (
        <fieldset>
          <legend>{label}</legend>
          {def.options.map((o) => (
            <ChoiceRow
              key={o.value}
              type="checkbox"
              checked={selected.has(o.value)}
              onChange={(e) => {
                const next = new Set(selected);
                if (e.target.checked) next.add(o.value);
                else next.delete(o.value);
                p.setParam(
                  key,
                  next.size
                    ? def.options
                        .filter((x) => next.has(x.value))
                        .map((x) => x.value)
                        .join(",")
                    : null,
                );
              }}
            >
              {o.label}
            </ChoiceRow>
          ))}
        </fieldset>
      );
    }
    case "boolean":
      return (
        <LabeledSelect
          label={label}
          value={draft[key] ?? ""}
          onChange={(e) => p.setParam(key, e.target.value || null)}
        >
          <option value="">Any</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </LabeledSelect>
      );
    case "numberRange": {
      const min = `${key}_min`;
      const max = `${key}_max`;
      return (
        <fieldset>
          <legend>{label}</legend>
          <div className="dt-row2">
            <LabeledInput
              label="From"
              type="number"
              inputMode="numeric"
              value={draft[min] ?? ""}
              onChange={(e) => p.setParam(min, e.target.value)}
            />
            <LabeledInput
              label="To"
              type="number"
              inputMode="numeric"
              value={draft[max] ?? ""}
              onChange={(e) => p.setParam(max, e.target.value)}
            />
          </div>
        </fieldset>
      );
    }
    case "dateRange":
      return (
        <fieldset>
          <legend>{label}</legend>
          <div className="dt-row2">
            <DateBox
              label="From"
              hint="DD-MM-YYYY"
              paramKey={`${key}_from`}
              draft={draft}
              setParam={p.setParam}
              setError={p.setError}
            />
            <DateBox
              label="To"
              hint="DD-MM-YYYY"
              paramKey={`${key}_to`}
              draft={draft}
              setParam={p.setParam}
              setError={p.setError}
            />
          </div>
          {p.error && (
            <div className="dt-field-error" role="alert">
              {p.error}
            </div>
          )}
        </fieldset>
      );
    case "relation":
      return <RelationBox {...p} id={id} def={def} />;
    default:
      return null;
  }
}

/** DD-MM-YYYY text box; the draft holds the ISO value the API wants. */
function DateBox({
  label,
  hint,
  paramKey,
  draft,
  setParam,
  setError,
}: {
  label: string;
  hint: string;
  paramKey: string;
  draft: FilterValues;
  setParam(k: string, v: string | null): void;
  setError(k: string, msg: string | null): void;
}) {
  const [text, setText] = useState(() => (draft[paramKey] ? formatDate(draft[paramKey]) : ""));
  const bad = text.trim() !== "" && parseDateInput(text) === null;
  return (
    <LabeledInput
      label={label}
      type="text"
      inputMode="numeric"
      placeholder={hint}
      value={text}
      aria-invalid={bad}
      onChange={(e) => {
        const t = e.target.value;
        setText(t);
        const iso = t.trim() === "" ? null : parseDateInput(t);
        if (t.trim() !== "" && iso === null) {
          setError(paramKey, `${label}: enter a real date as ${hint}.`);
        } else {
          setError(paramKey, null);
          setParam(paramKey, iso);
        }
      }}
    />
  );
}

function RelationBox({
  id,
  label,
  columnKey: key,
  def,
  draft,
  setParam,
  scope,
  company,
  labelOf,
  onLabels,
}: FieldProps & { id: string; def: Extract<FilterDef, { type: "relation" }> }) {
  const routeCompany = useParams().company;
  const [input, setInput] = useState("");
  const term = useDebounce(input, 250);
  const labelKey = def.labelKey ?? "name";
  const [known, setKnown] = useState<Record<string, string>>({});
  const ids = (draft[key] ?? "").split(",").filter(Boolean);
  const value: RelationOption[] = ids.map((i) => ({
    id: i,
    label: known[i] ?? labelOf(key, i) ?? i,
  }));

  const options = useQuery({
    queryKey: [
      listDomain(def.endpoint),
      scope === "company" ? (company ?? routeCompany ?? null) : null,
      "relation",
      def.endpoint,
      term,
    ],
    queryFn: () =>
      api
        .get<ListResponse<Record<string, unknown>>>(
          resolveListPath(def.endpoint, scope, company ?? routeCompany),
          {
            params: { search: term, pageSize: "25" },
          },
        )
        .then((r) =>
          r.data.results.map<RelationOption>((row) => ({
            id: String(row.id ?? ""),
            label: String(row[labelKey] ?? row.id ?? ""),
          })),
        ),
  });

  return (
    <div>
      <Autocomplete<RelationOption, true>
        multiple
        size="small"
        options={options.data ?? []}
        loading={options.isFetching}
        value={value}
        filterOptions={(x) => x}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        getOptionLabel={(o) => o.label}
        inputValue={input}
        onInputChange={(_, v, reason) => {
          if (reason !== "reset") setInput(v);
        }}
        onChange={(_, next) => {
          const l = Object.fromEntries(next.map((o) => [`${key}:${o.id}`, o.label]));
          setKnown((k) => ({ ...k, ...Object.fromEntries(next.map((o) => [o.id, o.label])) }));
          onLabels(l);
          setParam(key, next.length ? next.map((o) => o.id).join(",") : null);
        }}
        renderInput={(params) => (
          <TextField {...params} id={id} label={label} placeholder="Type to search" />
        )}
      />
    </div>
  );
}
