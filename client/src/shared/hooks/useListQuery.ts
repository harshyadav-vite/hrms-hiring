import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useCurrentCompany } from "@/shared/auth";

/** CONTRACTS section 3: every list endpoint answers with this envelope. */
export interface ListResponse<Row> {
  results: Row[];
  nextCursor: string | null;
  prevCursor: string | null;
  count: number;
}

/** "company" -> /c/<slug>/<endpoint>; "global" and "absolute" use the endpoint as given. */
export type ListScope = "company" | "global" | "absolute";

export function resolveListPath(
  endpoint: string,
  scope: ListScope,
  company: string | undefined,
): string {
  if (scope === "company") {
    if (!company)
      throw new Error("A company-scoped list needs a :company route param or a company prop.");
    return cpath(company, endpoint);
  }
  return endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
}

export function cleanParams(
  params: Record<string, string | undefined | null>,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(params))
    if (v !== undefined && v !== null && v !== "") out[k] = v;
  return out;
}

/** First path segment of an endpoint, e.g. "/applications/export" -> "applications" (the query-key domain).
 * A query string is not part of it: "/tags?include=switched-off" -> "tags". */
export function listDomain(endpoint: string): string {
  return endpoint.replace(/^\/+/, "").split(/[/?]/)[0] ?? "";
}

/**
 * Prefix that invalidates every list/relation query of a domain in a company:
 * `queryClient.invalidateQueries({ queryKey: listKeyPrefix("/applications", "vdtc") })`.
 */
export function listKeyPrefix(
  endpoint: string,
  company: string | null | undefined,
): [string, string | null] {
  return [listDomain(endpoint), company ?? null];
}

export interface UseListQueryOptions {
  scope?: ListScope;
  /** Defaults to the :company route param. */
  company?: string;
  enabled?: boolean;
}

/**
 * Cursor-paged list (CONTRACTS section 3). Query key: [domain, company, "list", endpoint, params] with
 * domain = first path segment of the endpoint, so a mutation in that domain invalidates it with
 * invalidateQueries({ queryKey: [domain, company] }). The previous page stays on screen while the next loads.
 */
export function useListQuery<Row>(
  endpoint: string,
  params: Record<string, string | undefined | null>,
  options: UseListQueryOptions = {},
): UseQueryResult<ListResponse<Row>> {
  const routeCompany = useCurrentCompany()?.slug;
  const scope = options.scope ?? "company";
  const company = options.company ?? routeCompany;
  const clean = cleanParams(params);
  return useQuery<ListResponse<Row>>({
    queryKey: [
      listDomain(endpoint),
      scope === "company" ? (company ?? null) : null,
      "list",
      endpoint,
      clean,
    ],
    queryFn: ({ signal }) =>
      api
        .get<ListResponse<Row>>(resolveListPath(endpoint, scope, company), {
          params: clean,
          signal,
        })
        .then((r) => r.data),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  });
}
