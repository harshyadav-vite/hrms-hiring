import { keepPreviousData, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useParams } from "react-router";
import { api, cpath } from "@/api/client";

/** CONTRACTS section 3: every list endpoint answers with this envelope. */
export interface ListResponse<Row> {
  results: Row[];
  nextCursor: string | null;
  prevCursor: string | null;
  count: number;
}

/** "company" -> /c/<slug>/<endpoint>; "global" and "absolute" use the endpoint as given. */
export type ListScope = "company" | "global" | "absolute";

export function resolveListPath(endpoint: string, scope: ListScope, company: string | undefined): string {
  if (scope === "company") {
    if (!company) throw new Error("A company-scoped list needs a :company route param or a company prop.");
    return cpath(company, endpoint);
  }
  return endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
}

export function cleanParams(params: Record<string, string | undefined | null>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") out[k] = v;
  return out;
}

export interface UseListQueryOptions {
  scope?: ListScope;
  /** Defaults to the :company route param. */
  company?: string;
  enabled?: boolean;
}

/**
 * Cursor-paged list (CONTRACTS section 3). Query key: [endpoint, company, params]. The previous page
 * stays on screen while the next one loads.
 */
export function useListQuery<Row>(
  endpoint: string,
  params: Record<string, string | undefined | null>,
  options: UseListQueryOptions = {},
): UseQueryResult<ListResponse<Row>> {
  const routeCompany = useParams().company;
  const scope = options.scope ?? "company";
  const company = options.company ?? routeCompany;
  const clean = cleanParams(params);
  return useQuery<ListResponse<Row>>({
    queryKey: [endpoint, scope === "company" ? company : null, clean],
    queryFn: ({ signal }) =>
      api
        .get<ListResponse<Row>>(resolveListPath(endpoint, scope, company), { params: clean, signal })
        .then((r) => r.data),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  });
}
