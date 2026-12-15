import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";

// Requisitions API (U11). Query keys follow AS-43: lists ["requisitions", company, "list", endpoint,
// params] (the DataTable owns them), details ["requisitions", company, "detail", id]; every write
// invalidates ["requisitions", company], which also refreshes the grid.

export type RequisitionState = "draft" | "submitted" | "approved" | "returned" | "closed";
export const REASON_VALUES = ["new_role", "replacement", "rehire"] as const;
export type RequisitionReason = (typeof REASON_VALUES)[number];

export interface RequisitionActions {
  edit: boolean;
  submit: boolean;
  approve: boolean;
  return: boolean;
  close: boolean;
}

export interface Requisition {
  id: string;
  /** Null for a draft: the number is given at the first submit. */
  number: string | null;
  departmentId: string;
  departmentName: string;
  departmentCode: string;
  roleTitle: string;
  grade: string;
  openings: number;
  reason: RequisitionReason;
  replacingWhom: string;
  /** Rehire only; personal data, internal screens only (never a candidate or public view). */
  formerEmployeeName: string;
  formerEmployeeId: string;
  justification: string;
  budgetMin: number | null;
  budgetMax: number | null;
  /** ISO date "YYYY-MM-DD". */
  targetJoining: string | null;
  state: RequisitionState;
  /** Approved or closed: no edits (F02). */
  locked: boolean;
  raisedById: string;
  raisedByName: string;
  decidedById: string | null;
  decidedByName: string | null;
  decidedAt: string | null;
  decisionNote: string;
  createdAt: string;
  updatedAt: string;
  /** What the signed-in user may do now (state, permission and separation of duties). */
  actions: RequisitionActions;
}

export const REQUISITIONS_ENDPOINT = "/requisitions";

export const requisitionKeys = {
  all: (company: string) => ["requisitions", company] as const,
  detail: (company: string, id: string) => ["requisitions", company, "detail", id] as const,
};

export function useRequisition(
  company: string,
  id: string | undefined,
): UseQueryResult<Requisition, ApiError> {
  return useQuery<Requisition, ApiError>({
    queryKey: requisitionKeys.detail(company, id ?? ""),
    queryFn: ({ signal }) =>
      api
        .get<Requisition>(cpath(company, `${REQUISITIONS_ENDPOINT}/${id}`), { signal })
        .then((r) => r.data),
    enabled: Boolean(id),
  });
}

/** Body of create and edit. Money is whole rupees; the date is ISO; empty optional values are null. */
export interface RequisitionInput {
  department: string;
  roleTitle: string;
  grade: string;
  openings: number;
  reason: RequisitionReason;
  replacingWhom: string;
  formerEmployeeName: string;
  formerEmployeeId: string;
  justification: string;
  budgetMin: number | null;
  budgetMax: number | null;
  targetJoining: string | null;
}

export function useSaveRequisition(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<
    { id?: string; values: RequisitionInput; expectedUpdatedAt?: string },
    Requisition
  >({
    mutationFn: async ({ id, values, expectedUpdatedAt }, ctx) => {
      const opts = { idempotencyKey: ctx.idempotencyKey };
      if (id) {
        return (
          await api.patch<Requisition>(
            cpath(company, `${REQUISITIONS_ENDPOINT}/${id}`),
            { ...values, expectedUpdatedAt },
            opts,
          )
        ).data;
      }
      return (await api.post<Requisition>(cpath(company, REQUISITIONS_ENDPOINT), values, opts))
        .data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: requisitionKeys.all(company) }),
  });
}

export type RequisitionAction = "submit" | "approve" | "return" | "close";

/** submit | approve | return | close. `comment` is required for return, optional otherwise. */
export function useRequisitionAction(company: string, action: RequisitionAction) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ id: string; comment?: string }, Requisition>({
    mutationFn: async ({ id, comment }, ctx) =>
      (
        await api.post<Requisition>(
          cpath(company, `${REQUISITIONS_ENDPOINT}/${id}/${action}`),
          comment ? { comment } : {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: requisitionKeys.all(company) }),
  });
}

type SelectionBody = { ids: string[] } | { filter: Record<string, string> };

export async function bulkApproveRequisitions(
  company: string,
  body: SelectionBody,
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `${REQUISITIONS_ENDPOINT}/bulk/approve`),
    body,
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}

export async function bulkReturnRequisitions(
  company: string,
  body: SelectionBody,
  comment: string,
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `${REQUISITIONS_ENDPOINT}/bulk/return`),
    { ...body, comment },
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}
