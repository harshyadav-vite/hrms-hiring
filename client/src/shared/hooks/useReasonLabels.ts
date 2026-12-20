import { useMemo } from "react";
import { useReasonOptions, type ReasonCategory } from "@/api/hooks/masterLists";
import { usePermission } from "@/shared/auth";

const NONE: readonly string[] = [];

/**
 * Active labels of one reason list for a staff screen (U54). Only people who may view masters ask
 * for the list; everyone else, and anyone while it loads or when it is empty or fails, gets no
 * options and so the plain text box, exactly as before the lists existed.
 */
export function useReasonLabels(company: string, category: ReasonCategory): readonly string[] {
  const allowed = usePermission("masters.view");
  const query = useReasonOptions(company, category, { enabled: allowed });
  return useMemo(
    () => (allowed && query.data ? query.data.map((o) => o.label) : NONE),
    [allowed, query.data],
  );
}
