/** CONTRACTS section 3: result of POST <resource>/bulk/<action>. */
export interface BulkRowResult {
  id: string;
  ok: boolean;
  code?: string;
  detail?: string;
}

export interface BulkResult {
  succeeded: number;
  failed: number;
  results: BulkRowResult[];
  /** Present when the server queued the work as a background job. */
  jobRunId?: string;
}

/**
 * What a bulk action is applied to. "ids" = the ticked rows; "filter" = every row matching the grid's
 * current filters (the two-step "Select all N matching"), sent as the filter, never as N ids.
 */
export type Selection =
  | { mode: "ids"; ids: string[] }
  | { mode: "filter"; filter: Record<string, string>; count: number };

export function selectionCount(sel: Selection): number {
  return sel.mode === "ids" ? sel.ids.length : sel.count;
}

/** Request body fragment for a bulk endpoint: {"ids":[…]} or {"filter":{…}}. */
export function selectionBody(
  sel: Selection,
): { ids: string[] } | { filter: Record<string, string> } {
  return sel.mode === "ids" ? { ids: sel.ids } : { filter: sel.filter };
}
