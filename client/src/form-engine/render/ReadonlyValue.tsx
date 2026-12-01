import { Link } from "@mui/material";
import type { ReactNode } from "react";
import { formatDateText, formatRupees } from "@/shared/components/fields/parsers";
import { isUrl } from "../engine/values";
import type { FileRef, Question } from "../schema";

/**
 * A stored answer as read-only text (readonly mode and the review step). Plain text only: user text
 * is never rendered as HTML, and links are made only for http(s) addresses the engine accepts.
 */
const EMPTY_TEXT = "—";

function optionLabel(q: Question, id: string): string {
  return q.options?.find((o) => o.id === id)?.label ?? id;
}

function rec(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
}

export function isSensitive(q: Question): boolean {
  return q.type === "compensation" || q.pii === "sensitive_pii";
}

export function ReadonlyValue({
  q,
  value,
  hideSensitive,
  fileViewer,
}: {
  q: Question;
  value: unknown;
  hideSensitive: boolean;
  fileViewer?: ((ref: FileRef) => void) | undefined;
}): ReactNode {
  if (hideSensitive && isSensitive(q)) return <span className="italic text-ink-3">Hidden</span>;
  if (
    value === undefined ||
    value === null ||
    value === "" ||
    (Array.isArray(value) && value.length === 0)
  ) {
    return <span className="text-ink-3">{EMPTY_TEXT}</span>;
  }
  switch (q.type) {
    case "yes_no":
      return value === true ? "Yes" : value === false ? "No" : EMPTY_TEXT;
    case "dropdown":
      return typeof value === "string" ? optionLabel(q, value) : EMPTY_TEXT;
    case "multiple_choice": {
      const r = rec(value);
      const id = typeof r.optionId === "string" ? r.optionId : "";
      if (id === "other") return `Other: ${typeof r.other === "string" ? r.other : ""}`;
      return id ? optionLabel(q, id) : EMPTY_TEXT;
    }
    case "checkboxes":
      return Array.isArray(value)
        ? value.map((id) => optionLabel(q, String(id))).join(", ")
        : EMPTY_TEXT;
    case "date":
      return typeof value === "string" ? formatDateText(value) || value : EMPTY_TEXT;
    case "compensation": {
      const amount = rec(value).amount;
      return typeof amount === "number" ? formatRupees(amount) : EMPTY_TEXT;
    }
    case "linear_scale":
      return `${String(value)} of ${q.validation?.scaleMax ?? 5}`;
    case "link":
      return typeof value === "string" && isUrl(value) ? (
        <Link href={value} target="_blank" rel="noopener noreferrer">
          {value}
        </Link>
      ) : (
        String(value)
      );
    case "file":
      return (
        <ul className="m-0 list-none p-0">
          {(Array.isArray(value) ? (value as FileRef[]) : []).map((f, i) => (
            <li key={`${f.filename}-${i}`}>
              {fileViewer ? (
                <button
                  type="button"
                  className="cursor-pointer border-0 bg-transparent p-0 text-brand-text underline"
                  onClick={() => fileViewer(f)}
                >
                  {f.filename}
                </button>
              ) : (
                f.filename
              )}
            </li>
          ))}
        </ul>
      );
    case "education":
      return (
        <ul className="m-0 list-none p-0">
          {(Array.isArray(value) ? value : []).map((row, i) => {
            const r = rec(row);
            return (
              <li key={i}>
                {String(r.degree ?? "")}, {String(r.institute ?? "")} ({String(r.year ?? "")}
                {r.score ? `, ${String(r.score)}` : ""})
              </li>
            );
          })}
        </ul>
      );
    case "experience":
      return (
        <ul className="m-0 list-none p-0">
          {(Array.isArray(value) ? value : []).map((row, i) => {
            const r = rec(row);
            const to = r.current ? "Present" : formatDateText(String(r.to ?? "")) || EMPTY_TEXT;
            return (
              <li key={i}>
                {String(r.role ?? "")} at {String(r.company ?? "")},{" "}
                {formatDateText(String(r.from ?? ""))} to {to}
              </li>
            );
          })}
        </ul>
      );
    default:
      return <span className="whitespace-pre-line">{String(value)}</span>;
  }
}
