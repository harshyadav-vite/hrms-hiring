import { formatDateLong, formatTime } from "@/shared/utils/format";
import type { TimelineEntry } from "@/api/hooks/status";

/** What happened and when, oldest first. Dates read "30 Nov 2026", times "02:30 PM" (IST). */
export function Timeline({ entries }: { entries: TimelineEntry[] }) {
  if (entries.length === 0) return null;
  const last = entries.length - 1;
  return (
    <section aria-labelledby="status-timeline-h" className="flex flex-col gap-3">
      <h2 id="status-timeline-h" className="m-0 text-2xl">
        Progress
      </h2>
      <ol className="m-0 flex list-none flex-col gap-0 p-0">
        {entries.map((entry, index) => (
          <li
            key={`${entry.label}-${entry.at}`}
            aria-current={index === last ? "step" : undefined}
            className="relative flex gap-3 pb-5 last:pb-0"
          >
            <span aria-hidden="true" className="flex flex-col items-center">
              <span
                className={`mt-1.5 block h-3 w-3 shrink-0 rounded-full border-2 ${
                  index === last ? "border-brand bg-brand" : "border-line-strong bg-surface"
                }`}
              />
              {index === last ? null : <span className="w-0.5 grow bg-line" />}
            </span>
            <div className="flex flex-col">
              <span className={index === last ? "font-semibold text-ink-1" : "text-ink-1"}>
                {entry.label}
                {index === last ? <span className="sr-only"> (current)</span> : null}
              </span>
              <time dateTime={entry.at} className="text-sm text-ink-3">
                {formatDateLong(entry.at)}, {formatTime(entry.at)}
              </time>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
