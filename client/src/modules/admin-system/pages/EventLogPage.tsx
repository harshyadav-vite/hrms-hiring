import { Drawer, IconButton } from "@mui/material";
import { useMemo, useState } from "react";
import type { EventRow } from "@/api/hooks/ops";
import { useMe } from "@/shared/auth/permissions";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { DataTable, type ColumnDef } from "@/shared/components/data-table";
import { ScrollRegion } from "@/shared/components/data-table/ScrollRegion";
import { Icon } from "@/shared/components/feedback";
import { formatDateTime } from "@/shared/utils/format";
import { parsePayload } from "../jsonDiff";
import { SOURCE_LABELS, sourceLabel } from "../labels";

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-ink-3">{label}</dt>
          <dd className="m-0 break-all text-ink-1">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function EventPanel({ event, onClose }: { event: EventRow; onClose: () => void }) {
  const payload = useMemo(() => parsePayload(event.payloadJson), [event.payloadJson]);
  return (
    <div className="flex w-[min(560px,100vw)] flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-2">
        <h2 id="event-panel-title" className="m-0 text-base font-semibold">
          Event details
        </h2>
        <IconButton aria-label="Close event details" onClick={onClose}>
          <Icon name="X" decorative />
        </IconButton>
      </div>
      <p className="m-0 text-sm text-ink-1">{event.summary}</p>
      <Facts
        rows={[
          ["When (IST)", formatDateTime(event.occurredAt)],
          ["Who", event.actorLabel || "—"],
          ["Company", event.companyCode ?? "All"],
          ["Done from", sourceLabel(event.source)],
          ["Technical admin", event.isPrivileged ? "Yes" : "No"],
        ]}
      />

      {payload.diff.length ? (
        <section aria-labelledby="event-diff-title">
          <h3 id="event-diff-title" className="m-0 mb-1 text-sm font-semibold">
            What changed
          </h3>
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-ink-3">
                <th scope="col" className="py-1 pr-2 font-medium">
                  Field
                </th>
                <th scope="col" className="py-1 pr-2 font-medium">
                  Before
                </th>
                <th scope="col" className="py-1 font-medium">
                  After
                </th>
              </tr>
            </thead>
            <tbody>
              {payload.diff.map((row) => (
                <tr key={row.field} className="border-t border-line align-top">
                  <th scope="row" className="py-1 pr-2 text-left font-mono text-xs font-normal">
                    {row.field}
                  </th>
                  <td className="whitespace-pre-wrap break-all py-1 pr-2 font-mono text-xs">
                    {row.before}
                  </td>
                  <td className="whitespace-pre-wrap break-all py-1 font-mono text-xs">
                    {row.after}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}

      <section aria-labelledby="event-tech-title" className="border-t border-line pt-3">
        <h3 id="event-tech-title" className="m-0 mb-2 text-sm font-semibold">
          Technical details
        </h3>
        <Facts
          rows={[
            ["Event", event.eventType],
            ["Subject", event.subjectType ? `${event.subjectType} ${event.subjectId ?? ""}` : "—"],
            ["Source", event.source],
            ["IP", event.ip ?? "—"],
            ["Request id", event.requestId || "—"],
          ]}
        />
        <section aria-labelledby="event-json-title">
          <h4 id="event-json-title" className="m-0 mb-1 mt-3 text-sm font-semibold text-ink-2">
            Recorded details (secrets are removed)
          </h4>
          {/* Rendered as text only: payload strings are never interpreted as HTML. */}
          <ScrollRegion
            label="Event payload as JSON, scrollable"
            className="max-h-96 overflow-auto rounded border border-line bg-surface-2 p-2"
          >
            <pre className="m-0 whitespace-pre-wrap break-all font-mono text-xs">{payload.pretty}</pre>
          </ScrollRegion>
        </section>
      </section>
    </div>
  );
}

export default function EventLogPage() {
  const me = useMe();
  const [open, setOpen] = useState<EventRow | null>(null);

  const columns = useMemo<ColumnDef<EventRow>[]>(
    () => [
      {
        key: "occurred",
        header: "When",
        sortable: true,
        filter: { type: "dateRange" },
        render: (r) => formatDateTime(r.occurredAt),
      },
      { key: "actor", header: "Who", sortable: true, searchable: true, render: (r) => r.actorLabel || "—" },
      {
        key: "companySlug",
        header: "Company",
        filter: {
          type: "enum",
          options: me.companies.map((c) => ({ value: c.slug, label: c.name })),
        },
        render: (r) => r.companyCode ?? "All",
      },
      { key: "summary", header: "What happened", render: (r) => r.summary },
      {
        key: "source",
        header: "Done from",
        filter: {
          type: "enum",
          options: Object.entries(SOURCE_LABELS).map(([value, label]) => ({ value, label })),
        },
        render: (r) => sourceLabel(r.source),
      },
      {
        key: "privileged",
        header: "Technical admin",
        filter: { type: "boolean", trueLabel: "Yes", falseLabel: "No" },
        render: (r) => (r.isPrivileged ? "Yes" : "No"),
      },
      {
        key: "eventType",
        header: "Event code",
        sortable: true,
        searchable: true,
        hiddenByDefault: true,
        filter: { type: "text" },
        render: (r) => r.eventType,
      },
      {
        key: "subjectType",
        header: "Subject type",
        hiddenByDefault: true,
        filter: { type: "text" },
        render: (r) => r.subjectType || "—",
      },
    ],
    [me.companies],
  );

  return (
    <div>
      <PageHeader
        title="Activity log"
        subtitle="Every change and access, read-only. Secrets are removed before anything is shown or exported."
      />
      <DataTable<EventRow>
        id="events"
        endpoint="/admin/events"
        scope="global"
        columns={columns}
        getRowId={(r) => r.id}
        searchPlaceholder="Search by person or event"
        defaultSort="-occurred"
        label="Activity log"
        exportScreen="Activity log"
        onRowOpen={(r) => setOpen(r)}
        emptyMessage={{ noData: "No events recorded yet", noMatch: "No events match your filters" }}
      />
      <Drawer
        anchor="right"
        open={open !== null}
        onClose={() => setOpen(null)}
        slotProps={{ paper: { "aria-labelledby": "event-panel-title" } }}
      >
        {open ? <EventPanel event={open} onClose={() => setOpen(null)} /> : null}
      </Drawer>
    </div>
  );
}
