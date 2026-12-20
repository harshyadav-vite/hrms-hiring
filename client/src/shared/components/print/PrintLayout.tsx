import type { ReactNode } from "react";
import { apiUrl } from "@/api/apiBase";
import { formatDateTime, type DateInput } from "@/shared/utils/format";
import "./print.css";

export interface PrintLayoutProps {
  companyName: string;
  logoUrl?: string | null;
  printedBy: string;
  printedAt: DateInput;
  children: ReactNode;
}

/** The text of the repeating footer (H15). Exported so tests and the server stamp can agree on it. */
export function printFooterText(printedBy: string, printedAt: DateInput): string {
  return `Printed by ${printedBy} on ${formatDateTime(printedAt)} · Confidential`;
}

/**
 * A4 print wrapper (plain divs: it nests inside the app shell's <main>): logo and company name on top, a footer repeated on every printed page, and
 * `<PrintPage>` children each start on a new page. Sets `@page` to A4 (see print.css).
 */
export function PrintLayout({
  companyName,
  logoUrl,
  printedBy,
  printedAt,
  children,
}: PrintLayoutProps) {
  return (
    <div className="print-root">
      <header className="print-header">
        {logoUrl ? (
          <img src={apiUrl(logoUrl)} alt={`${companyName} logo`} className="print-logo" />
        ) : null}
        <span className="print-company">{companyName}</span>
      </header>
      <div className="print-body">{children}</div>
      <footer className="print-footer">{printFooterText(printedBy, printedAt)}</footer>
    </div>
  );
}

/** One printed sheet: a page break follows it (except after the last one). */
export function PrintPage({ children }: { children: ReactNode }) {
  return <section className="print-page">{children}</section>;
}
