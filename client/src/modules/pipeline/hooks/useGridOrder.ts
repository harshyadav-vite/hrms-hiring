import type { QueryClient } from "@tanstack/react-query";
import { APPLICATIONS_ENDPOINT } from "@/api/hooks/applications";

/** Does a cached list query's params hold every one of `scope` (the grid's pinned params)? */
function holdsScope(params: unknown, scope: Record<string, string> | undefined): boolean {
  if (!scope) return true;
  const have = (params ?? {}) as Record<string, string>;
  return Object.entries(scope).every(([k, v]) => have[k] === v);
}

/**
 * The applicant ids in the order the grid last showed them (D13: J / K move through "the current
 * grid order"). DataTable keeps its page in the shared query cache under
 * `[domain, company, "list", endpoint, params]` (AS-43), so the drawer reads the loaded page of the
 * applicants grid from there instead of asking the grid for its rows.
 *
 * Two grids read the same endpoint (the company Applicants page and the job page), so the cache can
 * hold lists of other jobs and other tabs. The order is taken only from the grid on screen: queries
 * that a mounted grid is observing win over cached ones, and `scope` (the params the grid pins, such
 * as `job` and the stage tab) must all match. Without `scope` every list qualifies, as before.
 */
export function readGridOrder(
  qc: QueryClient,
  company: string,
  scope?: Record<string, string>,
): string[] {
  const hits = qc
    .getQueryCache()
    .findAll({ queryKey: ["applications", company, "list", APPLICATIONS_ENDPOINT] })
    .filter((q) => holdsScope((q.queryKey as unknown[])[4], scope));
  const mounted = hits.filter((q) => q.getObserversCount() > 0);
  let best: { at: number; ids: string[] } | null = null;
  for (const query of mounted.length > 0 ? mounted : hits) {
    const data = query.state.data as { results?: { id: string }[] } | undefined;
    if (!data?.results) continue;
    if (!best || query.state.dataUpdatedAt > best.at) {
      best = { at: query.state.dataUpdatedAt, ids: data.results.map((r) => r.id) };
    }
  }
  return best?.ids ?? [];
}

/** The id `delta` places from `current` in `ids`, or null at either end or when `current` is not there. */
export function neighbour(
  ids: string[],
  current: string | undefined,
  delta: 1 | -1,
): string | null {
  if (!current) return null;
  const at = ids.indexOf(current);
  if (at === -1) return null;
  return ids[at + delta] ?? null;
}
