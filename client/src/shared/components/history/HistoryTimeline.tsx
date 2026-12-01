import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useId, useState } from "react";
import { useParams } from "react-router";
import { api, cpath } from "@/api/client";
import type { ApiError } from "@/api/errors";
import { formatDateTime } from "@/shared/utils/format";
import "./history.css";

/** Shape of one history entry (CONTRACTS 4.8 `history_for` and 12.8). Values are already masked by the server. */
export interface HistoryItem {
  id: string;
  occurredAt: string;
  actorLabel: string;
  eventType: string;
  summary: string;
  changes?: Record<string, { before: unknown; after: unknown }>;
}

/** Resource history: GET <resource>/history, or an explicit `.../history/...` path (e.g. /history/application/<id>). */
export function useHistory(
  path: string,
  options: { company?: string; scope?: "company" | "absolute"; enabled?: boolean } = {},
): UseQueryResult<HistoryItem[], ApiError> {
  const routeCompany = useParams().company;
  const company = options.company ?? routeCompany;
  const scope = options.scope ?? "company";
  const clean = path.startsWith("/") ? path : `/${path}`;
  const full = /\/history(\/|$)/.test(clean) ? clean : `${clean}/history`;
  return useQuery<HistoryItem[], ApiError>({
    queryKey: ["history", scope === "company" ? company : null, full],
    queryFn: () => {
      if (scope === "company" && !company) throw new Error("useHistory needs a company.");
      return api
        .get<{ results: HistoryItem[] }>(
          scope === "company" ? cpath(company as string, full) : full,
        )
        .then((r) => r.data.results);
    },
    enabled: options.enabled ?? true,
  });
}

function humanizeField(key: string): string {
  const spaced = key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_.-]+/g, " ")
    .trim()
    .toLowerCase();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function shown(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "string" || typeof v === "number") return String(v);
  return JSON.stringify(v);
}

/** Plain-language activity list: what happened, who did it, when (IST), with before/after on request. */
export function HistoryTimeline({ items }: { items: HistoryItem[] }) {
  if (items.length === 0) return <p className="ht-empty">No history yet.</p>;
  return (
    <ol className="ht-list" aria-label="History, newest first">
      {items.map((it) => (
        <HistoryRow key={it.id} item={it} />
      ))}
    </ol>
  );
}

function HistoryRow({ item }: { item: HistoryItem }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const changes = Object.entries(item.changes ?? {});
  return (
    <li className="ht-item">
      <div className="ht-summary">{item.summary}</div>
      <div className="ht-meta">
        {item.actorLabel} ·{" "}
        <time dateTime={item.occurredAt}>{formatDateTime(item.occurredAt)}</time>
      </div>
      {changes.length > 0 && (
        <>
          <button
            type="button"
            className="ht-toggle"
            aria-expanded={open}
            aria-controls={panelId}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? (
              <ChevronDown size={14} aria-hidden="true" />
            ) : (
              <ChevronRight size={14} aria-hidden="true" />
            )}
            {open ? "Hide changes" : `Show changes (${changes.length})`}
          </button>
          {open && (
            <table id={panelId} className="ht-changes">
              <caption className="sr-only">Changes made</caption>
              <thead>
                <tr>
                  <th scope="col">Field</th>
                  <th scope="col">Before</th>
                  <th scope="col">After</th>
                </tr>
              </thead>
              <tbody>
                {changes.map(([field, c]) => (
                  <tr key={field}>
                    <th scope="row">{humanizeField(field)}</th>
                    <td>{shown(c.before)}</td>
                    <td>{shown(c.after)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </li>
  );
}
