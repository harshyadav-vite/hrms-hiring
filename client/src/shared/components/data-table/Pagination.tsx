import Button from "@mui/material/Button";
import { useId } from "react";
import { Icon } from "@/shared/components/feedback";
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
  /** True while a page is loading: the paging buttons wait. */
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
        <Button
          variant="outlined"
          disabled={!prevCursor || busy}
          onClick={() => onCursor(prevCursor ?? null)}
          aria-label="Previous page"
          startIcon={<Icon name="ChevronLeft" size={16} decorative />}
        >
          Previous
        </Button>
        <Button
          variant="outlined"
          disabled={!nextCursor || busy}
          onClick={() => onCursor(nextCursor ?? null)}
          aria-label="Next page"
          endIcon={<Icon name="ChevronRight" size={16} decorative />}
        >
          Next
        </Button>
      </nav>
    </div>
  );
}
