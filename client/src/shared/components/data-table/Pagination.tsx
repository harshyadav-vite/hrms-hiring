import { useId } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { PAGE_SIZES } from "@/shared/hooks/useUrlFilters";
import { formatNumber } from "@/shared/utils/format";

interface Props {
  pageSize: number;
  onPageSize(size: number): void;
  shown: number;
  count: number | undefined;
  prevCursor: string | null | undefined;
  nextCursor: string | null | undefined;
  onCursor(cursor: string | null): void;
  /** True while the first page is the one on screen (no prev cursor means page one). */
  busy?: boolean;
}

export function Pagination({
  pageSize,
  onPageSize,
  shown,
  count,
  prevCursor,
  nextCursor,
  onCursor,
  busy,
}: Props) {
  const selectId = useId();
  return (
    <div className="dt-footer">
      <span>
        {count === undefined ? "—" : `Showing ${formatNumber(shown)} of ${formatNumber(count)}`}
      </span>
      <span className="inline-flex items-center">
        <label htmlFor={selectId}>
          Rows per page{" "}
          <select
            id={selectId}
            value={pageSize}
            onChange={(e) => onPageSize(Number(e.target.value))}
          >
            {PAGE_SIZES.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </span>
      <nav className="dt-pager" aria-label="Pagination">
        <button
          type="button"
          className="dt-btn"
          disabled={!prevCursor || busy}
          onClick={() => onCursor(prevCursor ?? null)}
          aria-label="Previous page"
        >
          <ChevronLeft size={16} aria-hidden="true" />
          Previous
        </button>
        <button
          type="button"
          className="dt-btn"
          disabled={!nextCursor || busy}
          onClick={() => onCursor(nextCursor ?? null)}
          aria-label="Next page"
        >
          Next
          <ChevronRight size={16} aria-hidden="true" />
        </button>
      </nav>
    </div>
  );
}
