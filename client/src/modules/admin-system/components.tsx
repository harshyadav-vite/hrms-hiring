import type { ReactNode } from "react";
import { StatusBadge } from "@/shared/status";

/** A health or job status as the shared status chip (a word and a colour, never colour alone). */
export function StatusChip({ status, label }: { status: string; label?: string }) {
  return (
    <span data-status={status} className="inline-flex">
      <StatusBadge kind="health" value={status} {...(label ? { label } : {})} />
    </span>
  );
}

/** A compact card: a title, a status chip, and facts below. */
export function HealthCard({
  id,
  title,
  status,
  statusLabel,
  children,
  wide = false,
}: {
  id: string;
  title: string;
  status?: string;
  statusLabel?: string;
  children?: ReactNode;
  wide?: boolean;
}) {
  return (
    <section
      aria-labelledby={`${id}-title`}
      className={`rounded-ui border border-line bg-surface p-3 ${wide ? "md:col-span-2 xl:col-span-3" : ""}`}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 id={`${id}-title`} className="m-0 text-sm font-semibold text-ink-1">
          {title}
        </h2>
        {status ? (
          <StatusChip status={status} {...(statusLabel ? { label: statusLabel } : {})} />
        ) : null}
      </div>
      <div className="text-sm text-ink-2">{children}</div>
    </section>
  );
}

/** Label/value pairs as a description list. */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-ink-3">{label}</dt>
          <dd className="m-0 text-right tabular-nums text-ink-1">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
