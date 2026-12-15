import { useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Applicant tags admin (U56). List endpoint `/tags/admin` (DataTable, query domain "tags"); every write
// invalidates ["tags", company] (the grid) and ["applications", company] (suggestions, tag chips).
// Needs `applications.tags.manage`.

export const TAGS_ADMIN_ENDPOINT = "/tags/admin";
export const MAX_TAG_NAME = 60;
export const MIN_TAG_REASON = 3;

export interface TagAdminRow {
  id: string;
  name: string;
  uses: number;
  status: "active" | "inactive";
  /** Set when the tag was merged into another one (its name stays reserved). */
  mergedInto: { id: string; name: string } | null;
  deactivatedAt: string | null;
  deactivationReason: string;
  createdAt: string;
  updatedAt: string;
}

function useRefresh(company: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ["tags", company] }),
      qc.invalidateQueries({ queryKey: ["applications", company] }),
    ]);
}

const url = (company: string, id: string, action = "") =>
  cpath(company, `/tags/${id}${action ? `/${action}` : ""}`);

export function useRenameTag(company: string) {
  const refresh = useRefresh(company);
  return useIdempotentMutation<{ id: string; name: string }, TagAdminRow>({
    mutationFn: (v, ctx) =>
      api
        .patch<TagAdminRow>(
          url(company, v.id),
          { name: v.name },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSuccess: refresh,
  });
}

export function useMergeTag(company: string) {
  const refresh = useRefresh(company);
  return useIdempotentMutation<{ id: string; targetId: string }, TagAdminRow>({
    mutationFn: (v, ctx) =>
      api
        .post<TagAdminRow>(
          url(company, v.id, "merge"),
          { targetId: v.targetId },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSuccess: refresh,
  });
}

export function useDeactivateTag(company: string) {
  const refresh = useRefresh(company);
  return useIdempotentMutation<{ id: string; reason: string }, TagAdminRow>({
    mutationFn: (v, ctx) =>
      api
        .post<TagAdminRow>(
          url(company, v.id, "deactivate"),
          { reason: v.reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSuccess: refresh,
  });
}

export function useActivateTag(company: string) {
  const refresh = useRefresh(company);
  return useIdempotentMutation<{ id: string }, TagAdminRow>({
    mutationFn: (v, ctx) =>
      api
        .post<TagAdminRow>(
          url(company, v.id, "activate"),
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
        .then((r) => r.data),
    onSuccess: refresh,
  });
}
