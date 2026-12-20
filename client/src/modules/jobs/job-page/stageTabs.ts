import type { StageCounts } from "@/api/hooks/applications";

export interface StageTab {
  /** `open`, `closed` or a stage key; this is the value of `?stage=`. */
  id: string;
  label: string;
  /** Null while the counts are not known. */
  count: number | null;
  /** What the tab pins on the grid. Never taken from the URL: built from the counts payload. */
  params: Record<string, string>;
}

export const OPEN_TAB = "open";
export const CLOSED_TAB = "closed";

/**
 * All open (default), every stage in pipeline order, then Closed (rejected + withdrawn + offer
 * declined). Hired is a stage tab of its own: it is not "open". Without counts (still loading or
 * refused) only the two tabs that need no stage list are offered.
 */
export function buildStageTabs(counts: StageCounts | undefined): StageTab[] {
  const closedKeys = counts?.closed.map((c) => c.key) ?? [
    "rejected",
    "withdrawn",
    "offer_declined",
  ];
  const closedTotal = counts ? counts.closed.reduce((n, c) => n + c.count, 0) : null;
  return [
    { id: OPEN_TAB, label: "All open", count: counts?.open ?? null, params: { open: "true" } },
    ...(counts?.stages.map((s) => ({
      id: s.key,
      label: s.label,
      count: s.count,
      params: { stage: s.key },
    })) ?? []),
    {
      id: CLOSED_TAB,
      label: "Closed",
      count: closedTotal,
      params: { stage: closedKeys.join(",") },
    },
  ];
}

/** The tab `?stage=` names, else All open: an unknown value never reaches the API. */
export function activeStageTab(tabs: readonly StageTab[], raw: string | null): StageTab {
  const first = tabs[0] as StageTab;
  return tabs.find((t) => t.id === raw) ?? first;
}
