import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router";

// Grid state lives in the query string so a filtered grid is a shareable link and back/forward work
// (frontend guide "URL-synced state"). Filters, sort, page size and cursor are in the URL; the search
// text is NOT (it may be a person's name or phone number, so it never lands in history, bookmarks or
// logs) and lives in component state. Every URL name is prefixed with the grid id, so two grids on one
// route do not share state: ?applicants.status=open,paused&applicants.sort=-createdAt.

export const PAGE_SIZES = [25, 50, 100, 250] as const;
export type PageSize = (typeof PAGE_SIZES)[number];
export const DEFAULT_PAGE_SIZE: PageSize = 50;

/** Names (after the id prefix) the grid owns; every other prefixed name is a filter in API grammar. */
export const RESERVED_PARAMS = ["sort", "pageSize", "cursor"] as const;
const RESERVED = new Set<string>(RESERVED_PARAMS);

export interface UrlFilters {
  id: string;
  /** Search text (component state, not in the URL). */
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
  /** API query params: search, sort, pageSize, cursor and filters (no empty values, no id prefix). */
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

/** `id` names the grid: it prefixes the URL names and keys the saved column preferences (`dt:<id>`). */
export function useUrlFilters(id: string, options: UseUrlFiltersOptions = {}): UrlFilters {
  const { defaultSort = "", defaultPageSize = DEFAULT_PAGE_SIZE } = options;
  const prefix = `${id}.`;
  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearchState] = useState("");

  const sort = searchParams.get(`${prefix}sort`) ?? defaultSort;
  const pageSize = toPageSize(searchParams.get(`${prefix}pageSize`), defaultPageSize);
  const cursor = searchParams.get(`${prefix}cursor`) ?? "";

  const raw = searchParams.toString();
  const filters = useMemo(() => {
    const out: Record<string, string> = {};
    new URLSearchParams(raw).forEach((value, key) => {
      if (!key.startsWith(prefix) || value === "") return;
      const name = key.slice(prefix.length);
      if (name && !RESERVED.has(name)) out[name] = value;
    });
    return out;
  }, [raw, prefix]);

  const update = useCallback(
    (
      mutate: (next: URLSearchParams) => void,
      opts: { replace?: boolean; keepCursor?: boolean } = {},
    ) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          mutate(next);
          if (!opts.keepCursor) next.delete(`${prefix}cursor`);
          return next;
        },
        { replace: opts.replace ?? false },
      );
    },
    [setSearchParams, prefix],
  );

  const setSearch = useCallback(
    (value: string) => {
      setSearchState(value);
      // A new search starts again from the first page.
      if (cursor) update(() => {}, { replace: true });
    },
    [update, cursor],
  );

  const setFilterMany = useCallback(
    (values: Record<string, string | null>) =>
      update((n) => {
        for (const [k, v] of Object.entries(values)) {
          if (RESERVED.has(k)) continue;
          if (v === null || v === "") n.delete(prefix + k);
          else n.set(prefix + k, v);
        }
      }),
    [update, prefix],
  );

  const setFilter = useCallback(
    (key: string, value: string | null) => setFilterMany({ [key]: value }),
    [setFilterMany],
  );

  const setSort = useCallback(
    (value: string) =>
      update((n) => {
        if (value && value !== defaultSort) n.set(`${prefix}sort`, value);
        else n.delete(`${prefix}sort`);
      }),
    [update, defaultSort, prefix],
  );

  const setPageSize = useCallback(
    (size: number) =>
      update((n) => {
        if (size === defaultPageSize) n.delete(`${prefix}pageSize`);
        else n.set(`${prefix}pageSize`, String(toPageSize(String(size), defaultPageSize)));
      }),
    [update, defaultPageSize, prefix],
  );

  const setCursor = useCallback(
    (value: string | null) =>
      update(
        (n) => {
          if (value) n.set(`${prefix}cursor`, value);
          else n.delete(`${prefix}cursor`);
        },
        { keepCursor: true },
      ),
    [update, prefix],
  );

  const clearAll = useCallback(() => {
    setSearchState("");
    update((n) => {
      for (const key of Array.from(n.keys())) {
        if (key.startsWith(prefix) && !RESERVED.has(key.slice(prefix.length))) n.delete(key);
      }
    });
  }, [update, prefix]);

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
