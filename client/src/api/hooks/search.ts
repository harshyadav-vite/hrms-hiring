import { useQuery } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";

/** `GET /api/v1/c/<co>/search?search=<term>` (server: U23). The parameter is `search`, not `q`, so the
 * server's access-log redaction of `search` (AS-42) covers it. */
export interface SearchResult {
  kind: "application" | "job";
  id: string;
  title: string;
  subtitle: string;
  /** Router path to open, e.g. "/c/vdtc/applicants/<id>". */
  to: string;
}

export const MIN_SEARCH_LENGTH = 2;

/** Global search. Disabled until there are at least two characters. The term is not put in the key's URL. */
export function useGlobalSearch(company: string | null, term: string) {
  const q = term.trim();
  return useQuery({
    queryKey: ["search", company ?? "none", "list", "/search", { search: q }],
    queryFn: async ({ signal }) =>
      (
        await api.get<{ results: SearchResult[] }>(cpath(company ?? "", "/search"), {
          params: { search: q },
          signal,
        })
      ).data.results,
    enabled: company !== null && q.length >= MIN_SEARCH_LENGTH,
    staleTime: 15_000,
  });
}
