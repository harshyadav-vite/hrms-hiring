/**
 * Page sizes the server accepts for `pageSize` (server/core/pagination.py PAGE_SIZES). Any other
 * value is a 400, which the mocked unit tests never see (BUG-U59-01, BUG-U43-13).
 */
export const PAGE_SIZES = [25, 50, 100, 250] as const;
export type PageSize = (typeof PAGE_SIZES)[number];

/** The smallest accepted page size that holds `wanted` rows (the largest when none does). */
export function pageSizeFor(wanted: number): PageSize {
  return PAGE_SIZES.find((s) => s >= wanted) ?? 250;
}
