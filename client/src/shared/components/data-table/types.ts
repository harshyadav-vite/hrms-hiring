import type { ComponentType, ReactNode } from "react";
import type { BulkResult, Selection } from "../bulk/types";
import type { EmailType } from "../sent-history/types";

// CONTRACTS section 9.6 (props are contract) plus the v1.1 additions (section 12.4): getRowLabel.

export type FilterDef =
  | { type: "text" }
  | { type: "enum"; options: { value: string; label: string }[] }
  | { type: "dateRange" }
  | { type: "numberRange" }
  | {
      type: "boolean";
      /** Words for the two values ("Blocked" / "Removed"); default "Yes" / "No". */
      trueLabel?: string;
      falseLabel?: string;
    }
  | { type: "relation"; endpoint: string; labelKey?: string };

export interface ColumnDef<Row> {
  key: string;
  header: string;
  render?: (r: Row) => ReactNode;
  sortable?: boolean;
  /** Included in the placeholder text and (server-side) in the global search. */
  searchable?: boolean;
  filter?: FilterDef;
  align?: "left" | "right" | "center";
  width?: number;
  hiddenByDefault?: boolean;
  /** Default true. Set false for action columns and anything that must not be exported. */
  exportable?: boolean;
}

export interface BulkAction<Row> {
  id: string;
  label: string;
  /** Informational: the caller passes only the actions the user may run. */
  permission?: string;
  confirm(count: number): string;
  /** "danger" gives the confirm button the destructive style. Default "primary". */
  tone?: "primary" | "danger";
  disabledReason?(rows: Row[]): string | null;
  sendsEmailType?: EmailType;
  /**
   * Plain-words result (v1.7): "4 requisitions approved. 1 skipped." with the skipped rows and their
   * reasons. Without it the result dialog keeps its older "N succeeded, N failed" wording.
   */
  resultWording?: { nounSingular: string; nounPlural: string; pastVerb: string };
  /** `opts.idempotencyKey` is stable across a manual retry of the same action; pass it as `idempotencyKey` to the api call. */
  run?(sel: Selection, opts?: { idempotencyKey: string }): Promise<BulkResult>;
  Dialog?: ComponentType<{
    selection: Selection;
    rows: Row[];
    onDone(r: BulkResult): void;
    onClose(): void;
  }>;
}

/** The next step offered by an empty list. */
export interface EmptyAction {
  label: string;
  onClick?: () => void;
  to?: string;
}

export interface DataTableProps<Row> {
  /** Names the grid: keys the saved column preferences (`dt:<id>`). */
  id: string;
  endpoint: string;
  scope?: "company" | "global" | "absolute";
  columns: ColumnDef<Row>[];
  getRowId(r: Row): string;
  searchPlaceholder: string;
  /** API sort grammar, e.g. "-createdAt". */
  defaultSort?: string;
  fixedParams?: Record<string, string>;
  onRowOpen?(r: Row): void;
  selectable?: boolean;
  bulkActions?: BulkAction<Row>[];
  /** Enables the Export menu; used as the screen name in the toast and for `<endpoint>/export`. */
  exportScreen?: string;
  /**
   * `noData` is the bold line when the list is empty; `hint` and/or `action` say what to do next
   * ("No interviews yet." + "Schedule one from Applicants."). `noMatch` shows when filters hide every
   * row, with "Clear all filters".
   */
  emptyMessage: {
    noData: string;
    noMatch: string;
    /** A short next step, shown under the bold line. */
    hint?: string;
    /** A button (onClick) or link (to) for the next step. */
    action?: EmptyAction;
  };
  toolbarExtra?: ReactNode;
  /** Extra buttons in the bulk result dialog (for example "Open day sheet" after scheduling). */
  bulkResultActions?(result: BulkResult): ReactNode;
  rowTone?(r: Row): "warning" | "danger" | undefined;
  density?: "compact" | "comfortable";
  /** v1.1: accessible checkbox label, e.g. "Select application VDTC-AUD-2026-0042". */
  getRowLabel?(r: Row): string;
  /** Extra (not in CONTRACTS 9.6): accessible name for the table, default from `id`. Also names the
   * list in the loading and error texts ("Loading applicants…"); without it they say "this list". */
  label?: string;
  /** Extra: company slug when the grid is not inside a /c/:company route. */
  company?: string;
}
