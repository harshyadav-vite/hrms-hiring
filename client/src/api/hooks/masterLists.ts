import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
import type { ListResponse } from "@/shared/hooks/useListQuery";

// Data layer for the v1.6 masters (U44), shared by U45 (screen), U53 (skills, venues, signatories),
// U54 (reason pickers), U55 (form answer lists) and U41/U42 (company copy). `masters.ts` (U09) keeps
// the four original kinds; this file adds types and hooks for the new ones and for the new fields
// on locations. Query keys start with ["masters", company, ...] so every write made through
// `useSaveMaster` / `useSaveMasterList` invalidates them.

export type MasterListKind =
  "skills" | "qualifications" | "answer-lists" | "reasons" | "signatories";

interface MasterBase {
  id: string;
  status: "active" | "inactive";
  deactivatedAt: string | null;
  deactivationReason: string;
  createdAt: string;
  updatedAt: string;
}

export interface SkillRow extends MasterBase {
  /** At most 60 characters (the job form's own cap). */
  name: string;
}

export interface QualificationRow extends MasterBase {
  name: string;
}

export interface AnswerListRow extends MasterBase {
  name: string;
  description: string;
  itemCount: number;
}

export interface SignatoryRow extends MasterBase {
  name: string;
  /** Printed under the name on the offer letter. */
  title: string;
}

/**
 * `public` = candidates may be shown this list on public pages. Mirrors the server constant
 * `CANDIDATE_REASON_CATEGORIES` (apps/masters/models.py); a server test pins the two together.
 */
export const REASON_CATEGORIES = [
  { value: "offer_decline", label: "Offer declined by candidate", public: true },
  { value: "offer_withdraw", label: "Offer withdrawn", public: false },
  { value: "offer_revise", label: "Offer revised", public: false },
  { value: "candidate_withdraw", label: "Candidate withdraws application", public: true },
  { value: "document_reupload", label: "Document sent back", public: false },
  { value: "interview_cancel", label: "Interview cancelled", public: false },
  { value: "interview_postpone", label: "Interview postponed", public: false },
  { value: "interview_cant_attend", label: "Candidate cannot attend interview", public: true },
] as const;

export type ReasonCategory = (typeof REASON_CATEGORIES)[number]["value"];

export const reasonCategoryLabel = (category: string): string =>
  REASON_CATEGORIES.find((c) => c.value === category)?.label ?? category;

export interface ReasonRow extends MasterBase {
  /** The text stored by consumers (a snapshot), at most 200 characters. */
  label: string;
  category: ReasonCategory;
  /** Lower first inside a category; ties are listed alphabetically. */
  position: number;
}

/** A location row as returned since v1.6: `address` is the interview venue ("" when not set). */
export interface LocationRow extends MasterBase {
  name: string;
  code: string;
  address: string;
}

/** Limits that mirror the server (kinds.py / services.py). */
export const MASTER_LIMITS = {
  skillName: 60,
  answerListItems: 100,
  answerListItemLabel: 200,
  reasonLabel: 200,
  bulkSkills: 100,
  locationAddress: 300,
} as const;

const OPTIONS_PAGE = "250";
const OPTIONS_MAX_PAGES = 40;

async function fetchActive<Row>(
  company: string,
  kind: string,
  extra: Record<string, string>,
  signal?: AbortSignal,
): Promise<Row[]> {
  const rows: Row[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < OPTIONS_MAX_PAGES; page += 1) {
    const res: ListResponse<Row> = (
      await api.get<ListResponse<Row>>(cpath(company, `/masters/${kind}`), {
        params: {
          status: "active",
          pageSize: OPTIONS_PAGE,
          ...extra,
          ...(cursor ? { cursor } : {}),
        },
        signal,
      })
    ).data;
    rows.push(...res.results);
    cursor = res.nextCursor;
    if (!cursor) return rows;
  }
  throw new Error("Too many master rows to list as options");
}

// --- skills ---------------------------------------------------------------------------------

/** Page sizes the server accepts (server/core/pagination.py PAGE_SIZES); anything else is a 400. */
const SERVER_PAGE_SIZES = [25, 50, 100, 250] as const;
const pageSizeFor = (n: number): number =>
  SERVER_PAGE_SIZES.find((s) => s >= n) ?? SERVER_PAGE_SIZES[SERVER_PAGE_SIZES.length - 1]!;

/**
 * Names of active skills matching `search` (server search, at most `limit`, default 20), for the
 * job builder's suggestions. Pass an already debounced `search`. Free typing stays allowed.
 */
export function useSkillSuggestions(
  company: string,
  search: string,
  limit = 20,
  options: { enabled?: boolean } = {},
): UseQueryResult<string[]> {
  const term = search.trim();
  return useQuery<string[]>({
    enabled: options.enabled ?? true,
    queryKey: ["masters", company, "skills-suggest", term, limit],
    queryFn: async ({ signal }) => {
      const res = await api.get<ListResponse<SkillRow>>(cpath(company, "/masters/skills"), {
        params: { status: "active", pageSize: String(pageSizeFor(limit)), ...(term ? { search: term } : {}) },
        signal,
      });
      return res.data.results.slice(0, limit).map((r) => r.name);
    },
    staleTime: 60_000,
  });
}

/**
 * Deliberately outside the ["masters", company] prefix: the server reads job rows for every call, so
 * an unrelated masters write (a department, a location) must not refetch it. Writes that change
 * skills invalidate it explicitly (`useAddSkills`, `useSaveMasterList`, `useSaveMaster`).
 */
export const unlistedSkillsKey = (company: string) => ["skills-unlisted", company] as const;

export interface UnlistedSkill {
  name: string;
  /** Number of jobs (any state but archived) that use it. */
  jobs: number;
  lastUsedAt: string;
}

export interface UnlistedSkills {
  /** Total names not in the list; `results` holds at most 500 of them. */
  count: number;
  truncated: boolean;
  results: UnlistedSkill[];
}

/**
 * Skills typed on jobs that are not in the Skills list yet (needs `masters.view`). Only holders of
 * `masters.manage` get the names in `results`; everyone else gets `count` with an empty `results`.
 * The server reads job rows on each call, so load it lazily (not on every Masters page view).
 */
export function useUnlistedSkills(
  company: string,
  options: { enabled?: boolean; staleTime?: number; refetchOnWindowFocus?: boolean } = {},
): UseQueryResult<UnlistedSkills> {
  return useQuery<UnlistedSkills>({
    queryKey: unlistedSkillsKey(company),
    queryFn: async ({ signal }) =>
      (await api.get<UnlistedSkills>(cpath(company, "/masters/skills/unlisted"), { signal })).data,
    enabled: options.enabled ?? true,
    ...(options.staleTime !== undefined ? { staleTime: options.staleTime } : {}),
    ...(options.refetchOnWindowFocus !== undefined
      ? { refetchOnWindowFocus: options.refetchOnWindowFocus }
      : {}),
  });
}

export type BulkSkillOutcome = "created" | "reactivated" | "exists" | "invalid";

export interface AddSkillsResult {
  created: number;
  reactivated: number;
  exists: number;
  invalid: number;
  results: Array<{ name: string; outcome: BulkSkillOutcome; id: string | null }>;
}

/** "Add to list" / "Add all": at most 100 names per call (needs `masters.manage`). */
export function useAddSkills(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<{ names: string[] }, AddSkillsResult>({
    mutationFn: async ({ names }, ctx) =>
      (
        await api.post<AddSkillsResult>(
          cpath(company, "/masters/skills/bulk-create"),
          { names },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: ["masters", company] }),
        qc.invalidateQueries({ queryKey: unlistedSkillsKey(company) }),
      ]),
  });
}

// --- pickers (active rows only) ---------------------------------------------------------------

export interface NamedOption {
  id: string;
  name: string;
}

export function useQualificationOptions(company: string): UseQueryResult<NamedOption[]> {
  return useQuery<NamedOption[]>({
    queryKey: ["masters", company, "options", "/masters/qualifications"],
    queryFn: async ({ signal }) =>
      (
        await fetchActive<QualificationRow>(company, "qualifications", { sort: "name" }, signal)
      ).map((r) => ({ id: r.id, name: r.name })),
  });
}

export interface AnswerListOption extends NamedOption {
  description: string;
  itemCount: number;
}

/** Active answer lists for the form builder's "Fill from a list" menu. */
export function useAnswerListOptions(company: string): UseQueryResult<AnswerListOption[]> {
  return useQuery<AnswerListOption[]>({
    queryKey: ["masters", company, "options", "/masters/answer-lists"],
    queryFn: async ({ signal }) =>
      (await fetchActive<AnswerListRow>(company, "answer-lists", { sort: "name" }, signal)).map(
        (r) => ({ id: r.id, name: r.name, description: r.description, itemCount: r.itemCount }),
      ),
  });
}

export interface ReasonOption {
  id: string;
  label: string;
}

/**
 * Active reasons of one category in list order (position, then label). Staff screens only
 * (`masters.view`); public pages get `reasonOptions` in their own payload (U54). An empty result
 * means "show the plain text box".
 */
export function useReasonOptions(
  company: string,
  category: ReasonCategory,
  options: { enabled?: boolean } = {},
): UseQueryResult<ReasonOption[]> {
  return useQuery<ReasonOption[]>({
    queryKey: ["masters", company, "options", "/masters/reasons", category],
    queryFn: async ({ signal }) =>
      (
        await fetchActive<ReasonRow>(
          company,
          "reasons",
          { category, sort: "position,label" },
          signal,
        )
      ).map((r) => ({ id: r.id, label: r.label })),
    enabled: options.enabled ?? true,
  });
}

export interface SignatoryOption {
  id: string;
  name: string;
  title: string;
}

/** Active signatories for the offer release dialog ("Signed by"). */
export function useSignatoryOptions(company: string): UseQueryResult<SignatoryOption[]> {
  return useQuery<SignatoryOption[]>({
    queryKey: ["masters", company, "options", "/masters/signatories"],
    queryFn: async ({ signal }) =>
      (await fetchActive<SignatoryRow>(company, "signatories", { sort: "name" }, signal)).map(
        (r) => ({ id: r.id, name: r.name, title: r.title }),
      ),
  });
}

export interface VenueOption {
  id: string;
  name: string;
  address: string;
}

const VENUE_TEXT_MAX = 300;

/** Active locations that have an address, offered as interview venues. */
export function useVenueOptions(company: string): UseQueryResult<VenueOption[]> {
  return useQuery<VenueOption[]>({
    queryKey: ["masters", company, "options", "/masters/locations", "venues"],
    queryFn: async ({ signal }) =>
      (await fetchActive<LocationRow>(company, "locations", { sort: "name" }, signal))
        .filter((r) => r.address.trim() !== "")
        .map((r) => ({ id: r.id, name: r.name, address: r.address })),
  });
}

/** The text a venue pick puts into the interview's venue field ("Name: address", at most 300). */
export function venueText(option: VenueOption): string {
  const prefix = `${option.name}: `;
  if (prefix.length + option.address.length <= VENUE_TEXT_MAX) return prefix + option.address;
  // Too long: cut the address, never the name.
  const room = VENUE_TEXT_MAX - prefix.length;
  return room > 0
    ? (prefix + option.address.slice(0, room)).trimEnd()
    : option.name.slice(0, VENUE_TEXT_MAX);
}

// --- answer-list items --------------------------------------------------------------------------

export interface AnswerListItem {
  /** Stable across renames and reordering; forms derive option ids from it. */
  id: string;
  label: string;
  position: number;
}

export interface AnswerListItems {
  /** The list's id. */
  id: string;
  updatedAt: string;
  items: AnswerListItem[];
}

export function useAnswerListItems(
  company: string,
  listId: string | undefined,
): UseQueryResult<AnswerListItems> {
  return useQuery<AnswerListItems>({
    queryKey: ["masters", company, "answer-list-items", listId ?? null],
    queryFn: async ({ signal }) =>
      (
        await api.get<AnswerListItems>(cpath(company, `/masters/answer-lists/${listId}/items`), {
          signal,
        })
      ).data,
    enabled: Boolean(listId),
  });
}

export interface ItemInput {
  /** Send the id of an existing item to keep it (rename / move); omit it for a new item. */
  id?: string;
  label: string;
}

/** Replace the whole ordered item list (at most 100). 409 STALE_WRITE when `expectedUpdatedAt` is old. */
export function useSaveAnswerListItems(company: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<
    { listId: string; items: ItemInput[]; expectedUpdatedAt?: string },
    AnswerListItems
  >({
    mutationFn: async ({ listId, items, expectedUpdatedAt }, ctx) =>
      (
        await api.put<AnswerListItems>(
          cpath(company, `/masters/answer-lists/${listId}/items`),
          { items, expectedUpdatedAt },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["masters", company] }),
  });
}

// --- generic save for kinds with extra fields ----------------------------------------------------

/** Values for a create / edit. Only the fields a kind has are read by the server; others are ignored. */
export interface MasterListInput {
  name?: string;
  label?: string;
  code?: string;
  address?: string;
  title?: string;
  description?: string;
  category?: ReasonCategory;
  position?: number;
}

/** Create or edit one row of any kind, including the extra fields (location address, ...). */
export function useSaveMasterList<Row = MasterBase>(company: string, kind: string) {
  const qc = useQueryClient();
  return useIdempotentMutation<
    { id?: string; values: MasterListInput; expectedUpdatedAt?: string },
    Row
  >({
    mutationFn: async ({ id, values, expectedUpdatedAt }, ctx) => {
      const opts = { idempotencyKey: ctx.idempotencyKey };
      if (id) {
        return (
          await api.patch<Row>(
            cpath(company, `/masters/${kind}/${id}`),
            { ...values, expectedUpdatedAt },
            opts,
          )
        ).data;
      }
      return (await api.post<Row>(cpath(company, `/masters/${kind}`), values, opts)).data;
    },
    onSuccess: () => {
      if (kind === "skills") void qc.invalidateQueries({ queryKey: unlistedSkillsKey(company) });
      return qc.invalidateQueries({ queryKey: ["masters", company] });
    },
  });
}
