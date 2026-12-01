import { useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";
import { useListQuery, type ListResponse } from "@/shared/hooks/useListQuery";

// Masters API (U09). kind: departments | locations | employment-types | rejection-reasons.
// Query keys follow AS-43: ["masters", company, "list", endpoint, params]; every write invalidates
// ["masters", company]. Other units use `useMasterOptions` for pickers (active rows only).

export type MasterKind = "departments" | "locations" | "employment-types" | "rejection-reasons";

export interface MasterKindConfig {
  kind: MasterKind;
  /** Plural, as in headings: "Departments". */
  title: string;
  /** Lower-case singular, used in sentences: "department". */
  singular: string;
  /** Wire field holding the visible text. */
  labelKey: "name" | "label";
  /** Column / form field label. */
  labelHeader: string;
  hasCode: boolean;
  codeRequired: boolean;
}

export const MASTER_KINDS: readonly MasterKindConfig[] = [
  {
    kind: "departments",
    title: "Departments",
    singular: "department",
    labelKey: "name",
    labelHeader: "Name",
    hasCode: true,
    codeRequired: true,
  },
  {
    kind: "locations",
    title: "Locations",
    singular: "location",
    labelKey: "name",
    labelHeader: "Name",
    hasCode: true,
    codeRequired: false,
  },
  {
    kind: "employment-types",
    title: "Employment types",
    singular: "employment type",
    labelKey: "name",
    labelHeader: "Name",
    hasCode: false,
    codeRequired: false,
  },
  {
    kind: "rejection-reasons",
    title: "Rejection reasons",
    singular: "rejection reason",
    labelKey: "label",
    labelHeader: "Reason",
    hasCode: false,
    codeRequired: false,
  },
];

export function masterKindConfig(kind: string | undefined): MasterKindConfig | undefined {
  return MASTER_KINDS.find((k) => k.kind === kind);
}

export interface MasterRow {
  id: string;
  name?: string;
  label?: string;
  code?: string;
  status: "active" | "inactive";
  deactivatedAt: string | null;
  deactivationReason: string;
  createdAt: string;
  updatedAt: string;
}

export function masterText(row: MasterRow, config: MasterKindConfig): string {
  return (config.labelKey === "name" ? row.name : row.label) ?? "";
}

export const masterEndpoint = (kind: MasterKind) => `/masters/${kind}`;

export interface MasterOption {
  id: string;
  label: string;
  code?: string;
}

const PICKER_PARAMS = { status: "active", pageSize: "250" } as const;

/** Rows of one master for a company (all statuses unless `params.status` is given). */
export function useMasterList(
  company: string,
  kind: MasterKind,
  params: Record<string, string> = {},
): UseQueryResult<ListResponse<MasterRow>> {
  return useListQuery<MasterRow>(masterEndpoint(kind), params, { company });
}

/** id / label pairs of the active rows, for selects (requisitions, jobs, filters). */
export function useMasterOptions(
  company: string,
  kind: MasterKind,
): UseQueryResult<MasterOption[]> {
  const config = masterKindConfig(kind);
  const query = useListQuery<MasterRow>(
    masterEndpoint(kind),
    { ...PICKER_PARAMS, sort: config?.labelKey ?? "name" },
    { company },
  );
  return {
    ...query,
    data: query.data?.results.map((r) => ({
      id: r.id,
      label: config ? masterText(r, config) : (r.name ?? r.label ?? ""),
      ...(r.code ? { code: r.code } : {}),
    })),
  } as UseQueryResult<MasterOption[]>;
}

export interface MasterInput {
  name?: string;
  label?: string;
  code?: string;
}

export function useSaveMaster(company: string, kind: MasterKind) {
  const qc = useQueryClient();
  return useIdempotentMutation<
    { id?: string; values: MasterInput; expectedUpdatedAt?: string },
    MasterRow
  >({
    mutationFn: async ({ id, values, expectedUpdatedAt }, ctx) => {
      const opts = { idempotencyKey: ctx.idempotencyKey };
      if (id) {
        return (
          await api.patch<MasterRow>(
            cpath(company, `${masterEndpoint(kind)}/${id}`),
            { ...values, expectedUpdatedAt },
            opts,
          )
        ).data;
      }
      return (await api.post<MasterRow>(cpath(company, masterEndpoint(kind)), values, opts)).data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["masters", company] }),
  });
}

/** Bulk deactivate with a reason (the selection body comes from `selectionBody`). */
export async function bulkDeactivateMasters(
  company: string,
  kind: MasterKind,
  body: { ids: string[] } | { filter: Record<string, string> },
  reason: string,
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `${masterEndpoint(kind)}/bulk/deactivate`),
    { ...body, reason },
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}

export async function bulkActivateMasters(
  company: string,
  kind: MasterKind,
  body: { ids: string[] } | { filter: Record<string, string> },
  idempotencyKey?: string,
): Promise<BulkResult> {
  const res = await api.post<BulkResult>(
    cpath(company, `${masterEndpoint(kind)}/bulk/activate`),
    body,
    idempotencyKey ? { idempotencyKey } : undefined,
  );
  return res.data;
}
