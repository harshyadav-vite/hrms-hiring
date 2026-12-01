import DOMPurify from "dompurify";
import { useMemo } from "react";

// The same allow-list the server applies on save (apps/messaging/sanitizer.py). Message HTML is
// always passed through here before it is shown: a preview, a sent message in the log, anything.
const purify = DOMPurify(window);
purify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    node.setAttribute("rel", "noopener noreferrer");
    node.setAttribute("target", "_blank");
  }
});

const CONFIG = {
  ALLOWED_TAGS: [
    "p",
    "br",
    "strong",
    "em",
    "ul",
    "ol",
    "li",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
  ],
  ALLOWED_ATTR: ["href", "colspan", "rowspan"],
  ALLOWED_URI_REGEXP: /^(?:https?:|mailto:)/i,
};

export function sanitizeMessageHtml(html: string): string {
  return purify.sanitize(html, CONFIG);
}

/** Message or preview HTML, sanitised, inside a labelled region. */
export function SafeHtml({ html, label }: { html: string; label: string }) {
  const clean = useMemo(() => sanitizeMessageHtml(html), [html]);
  return (
    <div
      role="region"
      aria-label={label}
      className="email-preview rounded border border-line bg-white p-3 text-sm"
      // The only use of dangerouslySetInnerHTML in this module: `clean` is DOMPurify output limited
      // to the allow-list above (no scripts, styles, event handlers or javascript: links).
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  );
}
