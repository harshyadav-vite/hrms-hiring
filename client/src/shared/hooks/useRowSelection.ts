import { useCallback, useMemo, useState } from "react";
import type { Selection } from "@/shared/components/bulk/types";

// Selection for a paged grid (frontend guide "Bulk actions"):
//  - ticking rows keeps them selected across pages (by id);
//  - "Select all N matching" is a second, explicit step and then means the FILTER, not N ids;
//  - the grid clears the selection when its filters change.

export interface RowSelection<Row> {
  /** Ticked rows (those seen on screen). In all-matching mode this is only the rows already loaded. */
  rows: Row[];
  ids: string[];
  /** True after "Select all N matching" - the request will carry the filter. */
  allMatching: boolean;
  /** Rows selected, or the matching total in all-matching mode. */
  count: number;
  /** What a bulk request should send, or null when nothing is selected. */
  selection: Selection | null;
  isSelected(id: string): boolean;
  toggle(row: Row): void;
  /** "none" | "some" | "all" for the rows currently on screen. */
  pageState(pageRows: Row[]): "none" | "some" | "all";
  togglePage(pageRows: Row[]): void;
  selectAllMatching(): void;
  clear(): void;
}

export interface UseRowSelectionOptions {
  /** Filter params sent when all matching rows are selected (search + filters, no paging or sort). */
  filter: Record<string, string>;
  /** Server-reported total matching the filter. */
  total: number;
}

export function useRowSelection<Row>(
  getRowId: (r: Row) => string,
  { filter, total }: UseRowSelectionOptions,
): RowSelection<Row> {
  const [picked, setPicked] = useState<ReadonlyMap<string, Row>>(() => new Map());
  const [allMatching, setAllMatching] = useState(false);

  const isSelected = useCallback((id: string) => picked.has(id), [picked]);

  const toggle = useCallback(
    (row: Row) => {
      setPicked((cur) => {
        const next = new Map(cur);
        const id = getRowId(row);
        if (next.has(id)) next.delete(id);
        else next.set(id, row);
        return next;
      });
      // Unticking one row means it is no longer "everything".
      setAllMatching(false);
    },
    [getRowId],
  );

  const pageState = useCallback(
    (pageRows: Row[]) => {
      if (pageRows.length === 0) return "none" as const;
      const n = pageRows.filter((r) => picked.has(getRowId(r))).length;
      return n === 0
        ? ("none" as const)
        : n === pageRows.length
          ? ("all" as const)
          : ("some" as const);
    },
    [picked, getRowId],
  );

  const togglePage = useCallback(
    (pageRows: Row[]) => {
      setPicked((cur) => {
        const next = new Map(cur);
        const allOn = pageRows.length > 0 && pageRows.every((r) => next.has(getRowId(r)));
        for (const r of pageRows) {
          if (allOn) next.delete(getRowId(r));
          else next.set(getRowId(r), r);
        }
        return next;
      });
      setAllMatching(false);
    },
    [getRowId],
  );

  const clear = useCallback(() => {
    setPicked(new Map());
    setAllMatching(false);
  }, []);

  const selectAllMatching = useCallback(() => setAllMatching(true), []);

  const rows = useMemo(() => [...picked.values()], [picked]);
  const ids = useMemo(() => [...picked.keys()], [picked]);
  const selection = useMemo<Selection | null>(() => {
    if (allMatching) return { mode: "filter", filter, count: total };
    return ids.length ? { mode: "ids", ids } : null;
  }, [allMatching, filter, total, ids]);

  return {
    rows,
    ids,
    allMatching,
    count: allMatching ? total : ids.length,
    selection,
    isSelected,
    toggle,
    pageState,
    togglePage,
    selectAllMatching,
    clear,
  };
}
