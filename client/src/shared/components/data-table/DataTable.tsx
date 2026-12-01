import Skeleton from "@mui/material/Skeleton";
import { ArrowDown, ArrowUp, ArrowUpDown, ListFilter, Search, X } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router";
import { toast } from "sonner";
import { useDebounce } from "@/shared/hooks/useDebounce";
import { listKeyPrefix, useListQuery } from "@/shared/hooks/useListQuery";
import { useRowSelection } from "@/shared/hooks/useRowSelection";
import { useUrlFilters } from "@/shared/hooks/useUrlFilters";
import { cn } from "@/shared/utils/cn";
import { formatNumber } from "@/shared/utils/format";
import "./data-table.css";
import { BulkActionBar } from "../bulk/BulkActionBar";
import { BulkResultDialog } from "../bulk/BulkResultDialog";
import type { BulkResult } from "../bulk/types";
import { ColumnMenu } from "./ColumnMenu";
import { ExportMenu } from "./ExportMenu";
import type { ExportFormat, ExportRequest } from "./exportData";
import { FilterChips } from "./FilterChips";
import { buildChips, filterableColumns, type FilterChip } from "./filterModel";
import { FilterPanel } from "./FilterPanel";
import { Pagination } from "./Pagination";
import { ariaSortFor, cycleSort, formatSort, parseSort } from "./sort";
import type { ColumnDef, DataTableProps } from "./types";
import { useColumnPrefs } from "./useColumnPrefs";

const SKELETON_ROWS = 8;
const INTERACTIVE = "a,button,input,select,textarea,label,[role='checkbox'],[data-no-row-open]";

function humanize(id: string): string {
  const s = id.replace(/[-_.]+/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "Data";
}

function defaultCell(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" || typeof value === "number") return String(value);
  return "—";
}

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

export function DataTable<Row>(props: DataTableProps<Row>): ReactNode {
  const {
    id,
    endpoint,
    scope = "company",
    columns,
    getRowId,
    searchPlaceholder,
    defaultSort,
    fixedParams,
    onRowOpen,
    emptyMessage,
    toolbarExtra,
    rowTone,
    density = "compact",
    label,
    company,
    exportScreen,
    selectable = false,
    bulkActions,
    getRowLabel,
  } = props;

  const tableLabel = label ?? `${humanize(id)} list`;
  const url = useUrlFilters(id, defaultSort ? { defaultSort } : {});
  const searchRef = useRef<HTMLInputElement>(null);
  const routeCompany = useParams().company;

  // ---- search: local text, pushed to the URL 300 ms after typing stops ----
  const [searchText, setSearchText] = useState("");
  const debouncedSearch = useDebounce(searchText, 300);
  const latest = useRef({ search: url.search, setSearch: url.setSearch });
  latest.current = { search: url.search, setSearch: url.setSearch };
  useEffect(() => {
    // The search text is component state (never in the URL): apply it once typing pauses.
    const next = debouncedSearch.trim();
    if (next !== latest.current.search) latest.current.setSearch(next);
  }, [debouncedSearch]);

  // `/` focuses the search box (D13) unless the user is typing somewhere.
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTypingTarget(e.target)) return;
      e.preventDefault();
      searchRef.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // ---- data ----
  const params = useMemo(() => ({ ...url.params, ...fixedParams }), [url.params, fixedParams]);
  const query = useListQuery<Row>(endpoint, params, { scope, ...(company ? { company } : {}) });
  const rows = useMemo(() => query.data?.results ?? [], [query.data]);
  const count = query.data?.count;
  const firstLoad = query.isLoading && !query.data;
  const refetching = query.isFetching && !firstLoad;

  // ---- column control (show/hide, order, density; saved per grid) ----
  const prefs = useColumnPrefs(id, columns, density);
  const visibleColumns: ColumnDef<Row>[] = prefs.visible;

  // ---- filters and chips ----
  const [filterAnchor, setFilterAnchor] = useState<HTMLElement | null>(null);
  const hasFilterColumns = useMemo(() => filterableColumns(columns).length > 0, [columns]);
  const labels = useRelationLabels(id);
  const chips = useMemo(
    () => buildChips(columns, url.filters, labels.get),
    [columns, url.filters, labels.get],
  );
  const removeChip = (chip: FilterChip) => url.setFilterMany(chip.patch);
  const buildExport = (format: ExportFormat): ExportRequest => {
    const { cursor: _c, pageSize: _p, ...view } = { ...url.params, ...fixedParams };
    void _c;
    void _p;
    return {
      endpoint,
      scope,
      company: company ?? routeCompany,
      format,
      columns: visibleColumns.filter((c) => c.exportable !== false).map((c) => c.key),
      params: view,
      screen: exportScreen ?? id,
    };
  };

  // ---- sorting ----
  const sortKeys = useMemo(() => parseSort(url.sort), [url.sort]);
  const onSort = useCallback(
    (key: string, additive: boolean) => url.setSort(formatSort(cycleSort(sortKeys, key, additive))),
    [sortKeys, url],
  );

  // ---- selection and bulk actions ----
  const queryClient = useQueryClient();
  const filterParams = useMemo(() => {
    const f: Record<string, string> = { ...url.filters, ...fixedParams };
    if (url.search) f.search = url.search;
    return f;
  }, [url.filters, url.search, fixedParams]);
  const sel = useRowSelection<Row>(getRowId, { filter: filterParams, total: count ?? 0 });
  const [result, setResult] = useState<{ result: BulkResult; label: string } | null>(null);

  // A different filter means a different set of rows: drop the selection and say so.
  const filterSig = JSON.stringify(filterParams);
  const prevSig = useRef(filterSig);
  const { clear: clearSelection } = sel;
  const hadSelection = sel.count > 0;
  useEffect(() => {
    if (prevSig.current === filterSig) return;
    prevSig.current = filterSig;
    if (hadSelection) {
      clearSelection();
      toast.message("Selection cleared because the filters changed.");
    }
  }, [filterSig, hadSelection, clearSelection]);

  const pageRows = rows;
  const pageState = sel.pageState(pageRows);
  const checkAllRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (checkAllRef.current) checkAllRef.current.indeterminate = pageState === "some";
  }, [pageState]);
  const rowLabel = (r: Row) => getRowLabel?.(r) ?? `Select row ${getRowId(r)}`;
  const showSelectAllMatching =
    selectable &&
    pageState === "all" &&
    !sel.allMatching &&
    count !== undefined &&
    count > pageRows.length;

  // ---- row focus and keyboard (roving tabindex) ----
  const [focusIdx, setFocusIdx] = useState(0);
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  useEffect(() => {
    if (focusIdx >= rows.length) setFocusIdx(0);
  }, [rows.length, focusIdx]);

  const focusRowAt = (i: number) => {
    const el = bodyRef.current?.querySelector<HTMLElement>(`tr[data-row-index="${i}"]`);
    el?.focus();
  };

  const onRowKeyDown = (e: KeyboardEvent<HTMLTableRowElement>, row: Row, index: number) => {
    if (isTypingTarget(e.target)) return;
    const onRow = e.target === e.currentTarget;
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        focusRowAt(Math.min(rows.length - 1, index + 1));
        break;
      case "ArrowUp":
        e.preventDefault();
        focusRowAt(Math.max(0, index - 1));
        break;
      case "Home":
        if (onRow) {
          e.preventDefault();
          focusRowAt(0);
        }
        break;
      case "End":
        if (onRow) {
          e.preventDefault();
          focusRowAt(rows.length - 1);
        }
        break;
      case " ":
        if (onRow && selectable) {
          e.preventDefault();
          sel.toggle(row);
        }
        break;
      case "Enter":
        if (onRow && onRowOpen) {
          e.preventDefault();
          onRowOpen(row);
        }
        break;
      default:
    }
  };

  const onRowClick = (e: MouseEvent<HTMLTableRowElement>, row: Row) => {
    if (!onRowOpen || e.defaultPrevented) return;
    if ((e.target as HTMLElement).closest(INTERACTIVE)) return;
    // A text selection drag must not open the row.
    if (window.getSelection()?.toString()) return;
    onRowOpen(row);
  };

  // ---- states ----
  const clearAll = () => {
    setSearchText("");
    url.clearAll();
  };
  const hasFilters = url.activeCount > 0;
  const statusText = firstLoad
    ? `Loading ${humanize(id).toLowerCase()}…`
    : query.isError
      ? "Could not load the list."
      : count === undefined
        ? ""
        : `${formatNumber(count)} ${count === 1 ? "result" : "results"}`;

  const headerId = useId();

  return (
    <section className="dt-root" data-density={prefs.density} aria-labelledby={headerId}>
      <h2 id={headerId} className="sr-only">
        {tableLabel}
      </h2>

      <div className="dt-toolbar" role="search">
        <div className="dt-search">
          <Search size={15} aria-hidden="true" />
          <input
            ref={searchRef}
            type="search"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
            aria-keyshortcuts="/"
            autoComplete="off"
            spellCheck={false}
          />
          {searchText && (
            <button
              type="button"
              className="dt-search-clear"
              aria-label="Clear search"
              onClick={() => setSearchText("")}
            >
              <X size={14} aria-hidden="true" />
            </button>
          )}
        </div>
        {hasFilterColumns && (
          <button
            type="button"
            className="dt-btn"
            aria-haspopup="dialog"
            aria-expanded={Boolean(filterAnchor)}
            onClick={(e) => setFilterAnchor(e.currentTarget)}
          >
            <ListFilter size={15} aria-hidden="true" />
            Filters{chips.length > 0 ? ` (${chips.length})` : ""}
          </button>
        )}
        <div className="dt-toolbar-spacer" />
        {toolbarExtra}
        <ColumnMenu prefs={prefs} />
        {exportScreen && <ExportMenu build={buildExport} screen={exportScreen} />}
      </div>

      <FilterChips
        chips={chips}
        search={url.search}
        onRemoveChip={removeChip}
        onClearSearch={() => {
          setSearchText("");
          url.setSearch("");
        }}
        onClearAll={clearAll}
      />
      <FilterPanel
        anchor={filterAnchor}
        onClose={() => setFilterAnchor(null)}
        columns={columns}
        values={url.filters}
        scope={scope}
        company={company ?? routeCompany}
        labelOf={labels.get}
        onApply={(patch, found) => {
          labels.add(found);
          url.setFilterMany(patch);
        }}
      />

      {/* The scroll container must be keyboard-reachable so wide tables can be scrolled (a11y guide 9). */}
      {selectable && sel.selection && (
        <BulkActionBar<Row>
          selection={sel.selection}
          rows={sel.rows}
          actions={bulkActions ?? []}
          company={company ?? routeCompany}
          allMatching={sel.allMatching}
          onClear={sel.clear}
          onResult={(r, action) => {
            setResult({ result: r, label: action.label });
            void queryClient.invalidateQueries({
              queryKey: listKeyPrefix(
                endpoint,
                scope === "company" ? (company ?? routeCompany) : null,
              ),
            });
            sel.clear();
          }}
        />
      )}
      {showSelectAllMatching && (
        <div className="dt-selectall" role="status">
          All {formatNumber(pageRows.length)} rows on this page are selected.{" "}
          <button type="button" className="dt-btn dt-btn--link" onClick={sel.selectAllMatching}>
            Select all {formatNumber(count ?? 0)} matching
          </button>
        </div>
      )}
      {sel.allMatching && (
        <div className="dt-selectall" role="status">
          All {formatNumber(count ?? 0)} rows matching the filters are selected.{" "}
          <button type="button" className="dt-btn dt-btn--link" onClick={sel.clear}>
            Clear selection
          </button>
        </div>
      )}

      <div
        className="dt-scroll"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label={`${tableLabel}, scrollable`}
        aria-busy={firstLoad || refetching}
      >
        {firstLoad ? (
          <SkeletonTable columns={visibleColumns} />
        ) : query.isError ? (
          <div className="dt-state" role="alert">
            <strong>Could not load {humanize(id).toLowerCase()}</strong>
            <span>Check your connection and try again.</span>
            <button
              type="button"
              className="dt-btn dt-btn--primary"
              onClick={() => void query.refetch()}
            >
              Retry
            </button>
          </div>
        ) : rows.length === 0 ? (
          <div className="dt-state">
            <strong>{hasFilters ? emptyMessage.noMatch : emptyMessage.noData}</strong>
            {hasFilters && (
              <button type="button" className="dt-btn" onClick={clearAll}>
                Clear all filters
              </button>
            )}
          </div>
        ) : (
          <table
            className="dt-table"
            // eslint-disable-next-line jsx-a11y/no-noninteractive-element-to-interactive-role -- grid: arrow-key row model (a11y guide 9)
            role="grid"
            aria-label={tableLabel}
            aria-colcount={visibleColumns.length + (selectable ? 1 : 0)}
            aria-multiselectable={selectable || undefined}
          >
            <thead>
              <tr>
                {selectable && (
                  <th scope="col" className="dt-col-select">
                    <input
                      ref={checkAllRef}
                      type="checkbox"
                      aria-label="Select all rows on this page"
                      checked={pageState === "all"}
                      onChange={() => sel.togglePage(pageRows)}
                    />
                  </th>
                )}
                {visibleColumns.map((c) => (
                  <th
                    key={c.key}
                    scope="col"
                    aria-sort={c.sortable ? ariaSortFor(sortKeys, c.key) : undefined}
                    className={cn(
                      c.align === "right" && "dt-align-right",
                      c.align === "center" && "dt-align-center",
                    )}
                    style={c.width ? { width: c.width, minWidth: c.width } : undefined}
                  >
                    {c.sortable ? (
                      <SortButton column={c} sort={ariaSortFor(sortKeys, c.key)} onSort={onSort} />
                    ) : (
                      c.header
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody ref={bodyRef}>
              {rows.map((row, i) => {
                const rid = getRowId(row);
                const tone = rowTone?.(row);
                return (
                  <tr
                    key={rid}
                    data-row-index={i}
                    data-clickable={onRowOpen ? "true" : undefined}
                    className={cn("dt-row", tone && `dt-row--${tone}`)}
                    tabIndex={i === focusIdx ? 0 : -1}
                    onFocus={() => setFocusIdx(i)}
                    onClick={(e) => onRowClick(e, row)}
                    onKeyDown={(e) => onRowKeyDown(e, row, i)}
                    aria-selected={selectable ? sel.isSelected(rid) || sel.allMatching : undefined}
                  >
                    {selectable && (
                      <td className="dt-col-select" data-no-row-open>
                        <input
                          type="checkbox"
                          aria-label={rowLabel(row)}
                          checked={sel.isSelected(rid) || sel.allMatching}
                          onChange={() => sel.toggle(row)}
                          onClick={(e) => e.stopPropagation()}
                        />
                      </td>
                    )}
                    {visibleColumns.map((c) => (
                      <td
                        key={c.key}
                        className={cn(
                          c.align === "right" && "dt-align-right",
                          c.align === "center" && "dt-align-center",
                        )}
                      >
                        {c.render
                          ? c.render(row)
                          : defaultCell((row as Record<string, unknown>)[c.key])}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      <Pagination
        pageSize={url.pageSize}
        onPageSize={url.setPageSize}
        shown={rows.length}
        count={count}
        prevCursor={query.data?.prevCursor}
        nextCursor={query.data?.nextCursor}
        onCursor={url.setCursor}
        busy={refetching}
      />

      <div role="status" aria-live="polite" className="sr-only">
        {statusText}
      </div>
      {result && (
        <BulkResultDialog
          result={result.result}
          actionLabel={result.label}
          onClose={() => setResult(null)}
        />
      )}
    </section>
  );
}

const labelsKey = (id: string) => `dt:${id}:labels`;

/** Remembers display names of relation filter values so chips can read "Department: Audit" after a reload. */
function useRelationLabels(id: string) {
  const [map, setMap] = useState<Record<string, string>>(() => {
    try {
      const raw = window.sessionStorage.getItem(labelsKey(id));
      const v: unknown = raw ? JSON.parse(raw) : {};
      return typeof v === "object" && v !== null ? (v as Record<string, string>) : {};
    } catch {
      return {};
    }
  });
  const add = useCallback(
    (found: Record<string, string>) => {
      setMap((cur) => {
        const next = { ...cur, ...found };
        try {
          window.sessionStorage.setItem(labelsKey(id), JSON.stringify(next));
        } catch {
          /* ignore */
        }
        return next;
      });
    },
    [id],
  );
  const get = useCallback(
    (columnKey: string, value: string) => map[`${columnKey}:${value}`],
    [map],
  );
  return { get, add };
}

function SortButton<Row>({
  column,
  sort,
  onSort,
}: {
  column: ColumnDef<Row>;
  sort: "ascending" | "descending" | "none";
  onSort(key: string, additive: boolean): void;
}) {
  const Icon = sort === "ascending" ? ArrowUp : sort === "descending" ? ArrowDown : ArrowUpDown;
  return (
    <button
      type="button"
      className="dt-sort"
      data-active={sort !== "none"}
      onClick={(e) => onSort(column.key, e.shiftKey)}
    >
      {column.header}
      <Icon size={13} className="dt-sort-icon" aria-hidden="true" />
    </button>
  );
}

function SkeletonTable<Row>({ columns }: { columns: ColumnDef<Row>[] }) {
  return (
    <table className="dt-table" aria-hidden="true">
      <thead>
        <tr>
          {columns.map((c) => (
            <th key={c.key}>{c.header}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {Array.from({ length: SKELETON_ROWS }, (_, r) => (
          <tr key={r}>
            {columns.map((c) => (
              <td key={c.key}>
                <Skeleton variant="text" width="70%" />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
