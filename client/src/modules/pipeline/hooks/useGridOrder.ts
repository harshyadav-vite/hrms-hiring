import type { QueryClient } from "@tanstack/react-query";
import { APPLICATIONS_ENDPOINT } from "@/api/hooks/applications";

/**
 * The applicant ids in the order the grid last showed them (D13: J / K move through "the current
 * grid order"). DataTable keeps its page in the shared query cache under
 * `[domain, company, "list", endpoint, params]` (AS-43), so the drawer reads the most recently
 * loaded page of the applicants grid from there instead of asking the grid for its rows.
 */
export function readGridOrder(qc: QueryClient, company: string): string[] {
  const hits = qc.getQueryCache().findAll({
    queryKey: ["applications", company, "list", APPLICATIONS_ENDPOINT],
  });
  let best: { at: number; ids: string[] } | null = null;
  for (const query of hits) {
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
