import { formatDate, formatNumber } from "@/shared/utils/format";
import type { ColumnDef, FilterDef } from "./types";

// Pure helpers that map ColumnDef.filter <-> the API's filter grammar (CONTRACTS section 3):
//   text/enum/boolean/relation -> ?key=...   dateRange -> ?key_from= & ?key_to=   numberRange -> ?key_min= & ?key_max=

export type FilterValues = Record<string, string>;

export function paramKeysFor(key: string, def: FilterDef): string[] {
  if (def.type === "dateRange") return [`${key}_from`, `${key}_to`];
  if (def.type === "numberRange") return [`${key}_min`, `${key}_max`];
  return [key];
}

export interface FilterableColumn<Row> {
  column: ColumnDef<Row>;
  def: FilterDef;
}

export function filterableColumns<Row>(columns: ColumnDef<Row>[]): FilterableColumn<Row>[] {
  return columns.flatMap((column) => (column.filter ? [{ column, def: column.filter }] : []));
}

export interface FilterChip {
  id: string;
  /** Text shown on the chip, e.g. "Status: Open". */
  text: string;
  /** URL patch that removes just this chip (null deletes a param). */
  patch: Record<string, string | null>;
}

function splitList(v: string): string[] {
  return v
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function without(list: string[], item: string): string | null {
  const rest = list.filter((x) => x !== item);
  return rest.length ? rest.join(",") : null;
}

export type LabelLookup = (columnKey: string, value: string) => string | undefined;

export function buildChips<Row>(
  columns: ColumnDef<Row>[],
  filters: FilterValues,
  labelOf: LabelLookup,
): FilterChip[] {
  const chips: FilterChip[] = [];
  const claimed = new Set<string>();

  for (const { column, def } of filterableColumns(columns)) {
    const { key, header } = column;
    for (const p of paramKeysFor(key, def)) claimed.add(p);

    if (def.type === "text") {
      const v = filters[key];
      if (v) chips.push({ id: key, text: `${header} contains "${v}"`, patch: { [key]: null } });
    } else if (def.type === "enum") {
      const list = splitList(filters[key] ?? "");
      for (const v of list) {
        const label = def.options.find((o) => o.value === v)?.label ?? v;
        chips.push({
          id: `${key}:${v}`,
          text: `${header}: ${label}`,
          patch: { [key]: without(list, v) },
        });
      }
    } else if (def.type === "relation") {
      const list = splitList(filters[key] ?? "");
      for (const v of list) {
        chips.push({
          id: `${key}:${v}`,
          text: `${header}: ${labelOf(key, v) ?? "selected item"}`,
          patch: { [key]: without(list, v) },
        });
      }
    } else if (def.type === "boolean") {
      const v = filters[key];
      if (v === "true" || v === "false") {
        chips.push({
          id: key,
          text: `${header}: ${v === "true" ? (def.trueLabel ?? "Yes") : (def.falseLabel ?? "No")}`,
          patch: { [key]: null },
        });
      }
    } else if (def.type === "dateRange") {
      const from = filters[`${key}_from`];
      const to = filters[`${key}_to`];
      if (from || to) {
        const text =
          from && to
            ? `${header}: ${formatDate(from)} to ${formatDate(to)}`
            : from
              ? `${header}: from ${formatDate(from)}`
              : `${header}: until ${formatDate(to)}`;
        chips.push({ id: key, text, patch: { [`${key}_from`]: null, [`${key}_to`]: null } });
      }
    } else if (def.type === "numberRange") {
      const min = filters[`${key}_min`];
      const max = filters[`${key}_max`];
      if (min || max) {
        const fmt = (s: string) => formatNumber(Number(s));
        const text =
          min && max
            ? `${header}: ${fmt(min)} to ${fmt(max)}`
            : min
              ? `${header}: at least ${fmt(min)}`
              : `${header}: at most ${fmt(max ?? "")}`;
        chips.push({ id: key, text, patch: { [`${key}_min`]: null, [`${key}_max`]: null } });
      }
    }
  }

  // Anything else in the URL still narrows the list, so it still gets a chip (never an invisible filter).
  for (const [k, v] of Object.entries(filters)) {
    if (!claimed.has(k) && v)
      chips.push({ id: `other:${k}`, text: `${k}: ${v}`, patch: { [k]: null } });
  }
  return chips;
}

/** Keys the filter panel owns, so "Apply" can clear the ones left empty. */
export function allFilterParamKeys<Row>(columns: ColumnDef<Row>[]): string[] {
  return filterableColumns(columns).flatMap(({ column, def }) => paramKeysFor(column.key, def));
}
