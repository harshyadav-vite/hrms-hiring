import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

// Grid state lives in the query string so a filtered grid is a shareable link and back/forward work
// (frontend guide "URL-synced state"). The parameter names are the API's own filter grammar
// (CONTRACTS section 3), so the URL reads like the request: ?search=ravi&status=open,paused&sort=-createdAt.

export const PAGE_SIZES = [25, 50, 100, 250] as const;
export type PageSize = (typeof PAGE_SIZES)[number];
export const DEFAULT_PAGE_SIZE: PageSize = 50;

/** Query-string names the grid owns; every other name is a filter. */
export const RESERVED_PARAMS = ["search", "sort", "pageSize", "cursor"] as const;
const RESERVED = new Set<string>(RESERVED_PARAMS);

export interface UrlFilters {
  id: string;
  search: string;
  /** Filter params in API grammar: status -> "a,b", createdAt_from -> "2026-11-01", ... */
  filters: Record<string, string>;
  /** "-createdAt,name" (API grammar). Falls back to `defaultSort`. */
  sort: string;
  pageSize: PageSize;
  cursor: string;
  setSearch(value: string): void;
  /** Set one filter param; "" or null removes it. Resets paging. */
  setFilter(key: string, value: string | null): void;
  /** Set several filter params in one history entry. */
  setFilterMany(values: Record<string, string | null>): void;
  setSort(sort: string): void;
  setPageSize(size: number): void;
  setCursor(cursor: string | null): void;
  /** Remove every filter and the search; keeps sort and page size. */
  clearAll(): void;
  /** API query params: search, sort, pageSize, cursor and filters (no empty values). */
  params: Record<string, string>;
  /** Number of filter params plus one for a non-empty search. */
  activeCount: number;
}

export interface UseUrlFiltersOptions {
  defaultSort?: string;
  defaultPageSize?: PageSize;
}

function toPageSize(raw: string | null, fallback: PageSize): PageSize {
  const n = Number(raw);
  return (PAGE_SIZES as readonly number[]).includes(n) ? (n as PageSize) : fallback;
}

/**
 * `id` names the grid (it keys the saved column preferences, `dt:<id>`). One grid per route: the
 * query-string names are not prefixed with it, so two grids on one page would share state.
 */
export function useUrlFilters(id: string, options: UseUrlFiltersOptions = {}): UrlFilters {
  const { defaultSort = "", defaultPageSize = DEFAULT_PAGE_SIZE } = options;
  const [searchParams, setSearchParams] = useSearchParams();

  const search = searchParams.get("search") ?? "";
  const sort = searchParams.get("sort") ?? defaultSort;
  const pageSize = toPageSize(searchParams.get("pageSize"), defaultPageSize);
  const cursor = searchParams.get("cursor") ?? "";

  const raw = searchParams.toString();
  const filters = useMemo(() => {
    const out: Record<string, string> = {};
    new URLSearchParams(raw).forEach((value, key) => {
      if (!RESERVED.has(key) && value !== "") out[key] = value;
    });
    return out;
  }, [raw]);

  const update = useCallback(
    (mutate: (next: URLSearchParams) => void, opts: { replace?: boolean; keepCursor?: boolean } = {}) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          mutate(next);
          if (!opts.keepCursor) next.delete("cursor");
          return next;
        },
        { replace: opts.replace ?? false },
      );
    },
    [setSearchParams],
  );

  const setSearch = useCallback(
    (value: string) =>
      update(
        (n) => {
          if (value) n.set("search", value);
          else n.delete("search");
        },
        { replace: true },
      ),
    [update],
  );

  const setFilterMany = useCallback(
    (values: Record<string, string | null>) =>
      update((n) => {
        for (const [k, v] of Object.entries(values)) {
          if (RESERVED.has(k)) continue;
          if (v === null || v === "") n.delete(k);
          else n.set(k, v);
        }
      }),
    [update],
  );

  const setFilter = useCallback(
    (key: string, value: string | null) => setFilterMany({ [key]: value }),
    [setFilterMany],
  );

  const setSort = useCallback(
    (value: string) =>
      update((n) => {
        if (value && value !== defaultSort) n.set("sort", value);
        else n.delete("sort");
      }),
    [update, defaultSort],
  );

  const setPageSize = useCallback(
    (size: number) =>
      update((n) => {
        if (size === defaultPageSize) n.delete("pageSize");
        else n.set("pageSize", String(toPageSize(String(size), defaultPageSize)));
      }),
    [update, defaultPageSize],
  );

  const setCursor = useCallback(
    (value: string | null) =>
      update(
        (n) => {
          if (value) n.set("cursor", value);
          else n.delete("cursor");
        },
        { keepCursor: true },
      ),
    [update],
  );

  const clearAll = useCallback(
    () =>
      update((n) => {
        n.delete("search");
        for (const key of Array.from(n.keys())) if (!RESERVED.has(key)) n.delete(key);
      }),
    [update],
  );

  const params = useMemo(() => {
    const p: Record<string, string> = { ...filters, pageSize: String(pageSize) };
    if (search) p.search = search;
    if (sort) p.sort = sort;
    if (cursor) p.cursor = cursor;
    return p;
  }, [filters, pageSize, search, sort, cursor]);

  return {
    id,
    search,
    filters,
    sort,
    pageSize,
    cursor,
    setSearch,
    setFilter,
    setFilterMany,
    setSort,
    setPageSize,
    setCursor,
    clearAll,
    params,
    activeCount: Object.keys(filters).length + (search ? 1 : 0),
  };
}
