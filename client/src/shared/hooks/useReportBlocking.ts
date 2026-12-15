import { useEffect } from "react";

/**
 * Tells the job builder host (via a section's `onBlockingChange`) why leaving the tab would lose
 * edits, or null when it would not. Cleared when the section unmounts.
 */
export function useReportBlocking(
  report: ((reason: string | null) => void) | undefined,
  reason: string | null,
): void {
  useEffect(() => {
    report?.(reason);
  }, [report, reason]);
  useEffect(() => () => report?.(null), [report]);
}
