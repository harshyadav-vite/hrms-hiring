import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { BulkResult } from "@/shared/components/bulk/types";
import { useListQuery, type ListResponse } from "@/shared/hooks/useListQuery";
import { MASTER_LIMITS, REASON_CATEGORIES, unlistedSkillsKey } from "./masterLists";

// Masters API (U09, extended by U45 for the v1.6 kinds). Query keys follow AS-43:
// ["masters", company, "list", endpoint, params]; every write invalidates ["masters", company].
// Other units use `useMasterOptions` for pickers (active rows only); the new kinds also have
// purpose-built pickers in `masterLists.ts` (U44).

export type MasterKind =
  | "departments"
  | "locations"
  | "employment-types"
  | "rejection-reasons"
  | "skills"
  | "qualifications"
  | "answer-lists"
  | "reasons"
  | "signatories";

/** Navigation groups on the Masters screen, in display order. */
export const MASTER_GROUPS = ["Organisation", "Hiring lists", "Reasons", "Offers"] as const;
export type MasterGroup = (typeof MASTER_GROUPS)[number];

/** A field a kind has besides its label and code (mirrors `ExtraField` in apps/masters/kinds.py). */
export interface MasterFieldConfig {
  /** Wire key. */
  key: "address" | "title" | "description" | "category" | "position";
  label: string;
  type: "text" | "choice" | "int";
  required?: boolean;
  /** Text length cap, or the largest number for an `int`. */
  max: number;
  hint?: string;
  options?: readonly { value: string; label: string }[];
}

export interface MasterKindConfig {
  kind: MasterKind;
  /** Navigation group. */
  group: MasterGroup;
  /** Plural, as in headings: "Departments". */
  title: string;
  /** Lower-case singular, used in sentences: "department". */
  singular: string;
  /** Wire field holding the visible text. */
  labelKey: "name" | "label";
  /** Column / form field label. */
  labelHeader: string;
  /** Longest label the server accepts. */
  labelMax: number;
  hasCode: boolean;
  codeRequired: boolean;
  /** Extra fields, shown as columns and in the form. */
  fields: readonly MasterFieldConfig[];
}

const REASON_CATEGORY_OPTIONS = REASON_CATEGORIES.map(({ value, label }) => ({ value, label }));

export const MASTER_KINDS: readonly MasterKindConfig[] = [
  {
    kind: "departments",
    group: "Organisation",
    title: "Departments",
    singular: "department",
    labelKey: "name",
    labelHeader: "Name",
    labelMax: 120,
    hasCode: true,
    codeRequired: true,
    fields: [],
  },
  {
    kind: "locations",
    group: "Organisation",
    title: "Locations",
    singular: "location",
    labelKey: "name",
    labelHeader: "Name",
    labelMax: 120,
    hasCode: true,
    codeRequired: false,
    fields: [
      {
        key: "address",
        label: "Address",
        type: "text",
        max: MASTER_LIMITS.locationAddress,
        hint: "Optional, one line. Offered as the venue when you schedule interviews.",
      },
    ],
  },
  {
    kind: "employment-types",
    group: "Organisation",
    title: "Employment types",
    singular: "employment type",
    labelKey: "name",
    labelHeader: "Name",
    labelMax: 80,
    hasCode: false,
    codeRequired: false,
    fields: [],
  },
  {
    kind: "skills",
    group: "Hiring lists",
    title: "Skills",
    singular: "skill",
    labelKey: "name",
    labelHeader: "Skill",
    labelMax: MASTER_LIMITS.skillName,
    hasCode: false,
    codeRequired: false,
    fields: [],
  },
  {
    kind: "qualifications",
    group: "Hiring lists",
    title: "Qualifications",
    singular: "qualification",
    labelKey: "name",
    labelHeader: "Qualification",
    labelMax: 120,
    hasCode: false,
    codeRequired: false,
    fields: [],
  },
  {
    kind: "answer-lists",
    group: "Hiring lists",
    title: "Answer lists",
    singular: "answer list",
    labelKey: "name",
    labelHeader: "Name",
    labelMax: 120,
    hasCode: false,
    codeRequired: false,
    fields: [
      {
        key: "description",
        label: "Description",
        type: "text",
        max: 300,
        hint: "Optional, one line. Helps form builders pick the right list.",
      },
    ],
  },
  {
    kind: "rejection-reasons",
    group: "Reasons",
    title: "Rejection reasons",
    singular: "rejection reason",
    labelKey: "label",
    labelHeader: "Reason",
    labelMax: 200,
    hasCode: false,
    codeRequired: false,
    fields: [],
  },
  {
    kind: "reasons",
    group: "Reasons",
    title: "Reason lists",
    singular: "reason",
    labelKey: "label",
    labelHeader: "Reason",
    labelMax: MASTER_LIMITS.reasonLabel,
    hasCode: false,
    codeRequired: false,
    fields: [
      {
        key: "category",
        label: "Used for",
        type: "choice",
        required: true,
        max: 40,
        options: REASON_CATEGORY_OPTIONS,
      },
      {
        key: "position",
        label: "Position",
        type: "int",
        max: 9999,
        hint: "Optional. Lower numbers are listed first.",
      },
    ],
  },
  {
    kind: "signatories",
    group: "Offers",
    title: "Signatories",
    singular: "signatory",
    labelKey: "name",
    labelHeader: "Name",
    labelMax: 120,
    hasCode: false,
    codeRequired: false,
    fields: [
      {
        key: "title",
        label: "Title",
        type: "text",
        required: true,
        max: 120,
        hint: "Printed under the name on the offer letter, for example Director, HR.",
      },
    ],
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
  /** Locations. */
  address?: string;
  /** Signatories. */
  title?: string;
  /** Answer lists. */
  description?: string;
  itemCount?: number;
  /** Reason lists. */
  category?: string;
  position?: number;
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

/** Rows of one master for a company (all statuses unless `params.status` is given). */
export function useMasterList(
  company: string,
  kind: MasterKind,
  params: Record<string, string> = {},
): UseQueryResult<ListResponse<MasterRow>> {
  return useListQuery<MasterRow>(masterEndpoint(kind), params, { company });
}

const OPTIONS_PAGE = "250";
const OPTIONS_MAX_PAGES = 40; // 10,000 rows: a master list never gets near this

/** id / label pairs of the active rows, for selects (requisitions, jobs, filters). Pages through every active row. */
export function useMasterOptions(
  company: string,
  kind: MasterKind,
  options: { enabled?: boolean } = {},
): UseQueryResult<MasterOption[]> {
  const config = masterKindConfig(kind);
  const endpoint = masterEndpoint(kind);
  return useQuery<MasterOption[]>({
    enabled: options.enabled ?? true,
    queryKey: ["masters", company, "options", endpoint],
    queryFn: async ({ signal }) => {
      const options: MasterOption[] = [];
      let cursor: string | null = null;
      for (let page = 0; page < OPTIONS_MAX_PAGES; page += 1) {
        const res: ListResponse<MasterRow> = (
          await api.get<ListResponse<MasterRow>>(cpath(company, endpoint), {
            params: {
              status: "active",
              pageSize: OPTIONS_PAGE,
              sort: config?.labelKey ?? "name",
              ...(cursor ? { cursor } : {}),
            },
            signal,
          })
        ).data;
        for (const r of res.results) {
          options.push({
            id: r.id,
            label: config ? masterText(r, config) : (r.name ?? r.label ?? ""),
            ...(r.code ? { code: r.code } : {}),
          });
        }
        cursor = res.nextCursor;
        if (!cursor) return options;
      }
      throw new Error("Too many master rows to list as options");
    },
  });
}

export interface MasterInput {
  name?: string;
  label?: string;
  code?: string;
  address?: string;
  title?: string;
  description?: string;
  category?: string;
  position?: number;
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
    onSuccess: () => {
      if (kind === "skills") void qc.invalidateQueries({ queryKey: unlistedSkillsKey(company) });
      return qc.invalidateQueries({ queryKey: ["masters", company] });
    },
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
