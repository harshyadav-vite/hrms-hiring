import { useMemo } from "react";
import {
  EMAIL_POLICY,
  JOB_TEXT_POLICY,
  sanitizeHtml,
  sanitizeMessageHtml,
  type HtmlPolicy,
} from "@/shared/components/rich-text/sanitize";

// The allow-lists live in shared/components/rich-text/sanitize.ts, each mirroring a server policy
// (core/html_sanitizer.py). Message HTML is always passed through here before it is shown: a
// preview, a sent message in the log, anything. Job texts (careers page, builder preview) use the
// job policy. This file holds the only dangerouslySetInnerHTML for sanitised HTML.
export { sanitizeMessageHtml };

export type SafeHtmlPolicy = "email" | "job";

const POLICIES: Record<SafeHtmlPolicy, HtmlPolicy> = { email: EMAIL_POLICY, job: JOB_TEXT_POLICY };

interface SafeHtmlProps {
  html: string;
  /** Names the region for screen readers. Required for the email policy; a job text is read as part
   * of its page, so it is optional there (no label, no landmark). */
  label?: string;
  /** "email" (default: message and template HTML) or "job" (description, responsibilities, requirements). */
  policy?: SafeHtmlPolicy;
  className?: string;
}

/** Message or job-text HTML, sanitised with the chosen policy, inside an optionally labelled region. */
export function SafeHtml({ html, label, policy = "email", className }: SafeHtmlProps) {
  const clean = useMemo(() => sanitizeHtml(html, POLICIES[policy]), [html, policy]);
  const classes =
    className ??
    (policy === "job"
      ? "rich-text"
      : "email-preview rounded border border-line bg-white p-3 text-sm");
  return (
    <div
      {...(label ? { role: "region", "aria-label": label } : {})}
      className={classes}
      // The only use of dangerouslySetInnerHTML for sanitised HTML in the client: `clean` is
      // DOMPurify output limited to the policy's allow-list (no scripts, styles, event handlers or
      // javascript: links), and every link opens in a new tab with rel=noopener noreferrer.
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  );
}
