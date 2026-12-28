import type { ReactNode } from "react";
import { EMPTY } from "@/shared/utils/format";

export interface DetailItem {
  label: string;
  value: ReactNode;
  /** Spans both columns (long text, addresses). */
  wide?: boolean;
}

export interface DetailListProps {
  items: DetailItem[];
  /** 1 forces a single column; default is 1 on phones and 2 from the small breakpoint. */
  columns?: 1 | 2;
  className?: string;
}

function isEmpty(value: ReactNode): boolean {
  return value === null || value === undefined || value === false || value === "";
}

/** Read-only label and value pairs. Labels are sentence case in ink-3; a missing value shows "—". */
export function DetailList({ items, columns = 2, className }: DetailListProps) {
  return (
    <dl
      className={`m-0 grid grid-cols-1 gap-x-6 gap-y-3 ${columns === 2 ? "sm:grid-cols-2" : ""} ${className ?? ""}`.trim()}
    >
      {items.map((item) => (
        <div
          key={item.label}
          className={`min-w-0 ${item.wide && columns === 2 ? "sm:col-span-2" : ""}`.trim()}
        >
          <dt className="text-xs text-ink-3">{item.label}</dt>
          <dd className="m-0 break-words text-ink-1">{isEmpty(item.value) ? EMPTY : item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
