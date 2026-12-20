import DOMPurify, { type Config } from "dompurify";

/**
 * The HTML allow-lists of the client, one per kind of text. Both mirror a server policy in
 * `server/core/html_sanitizer.py`; the server is the authority and sanitises on write, this is the
 * second pass on read (OWASP A03, stored XSS). Everything that is shown as HTML goes through
 * `sanitizeHtml`; `SafeHtml` is the only place that puts the result in the page.
 *
 * Keep the job policy in step with `JOB_TEXT_POLICY` (tags p, br, strong, em, u, h3, h4, ul, ol, li,
 * a; attribute a[href]; schemes http, https, mailto). `sanitize.test.ts` runs the server's shared
 * vector table (`server/core/tests/data/job_text_xss_vectors.json`) through both.
 */
export interface HtmlPolicy {
  readonly name: "email" | "job";
  readonly tags: readonly string[];
  readonly attrs: readonly string[];
  /** A link address is kept only when it starts like this (after DOMPurify strips whitespace). */
  readonly uri: RegExp;
  /** Removed together with what is inside them (DOMPurify keeps the text of other dropped tags). */
  readonly dropWithContent: readonly string[];
}

/** Email templates and message previews (apps/messaging, EMAIL_POLICY). Behaviour unchanged by U48. */
export const EMAIL_POLICY: HtmlPolicy = {
  name: "email",
  tags: [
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
  attrs: ["href", "colspan", "rowspan"],
  uri: /^(?:https?:|mailto:)/i,
  dropWithContent: [],
};

/** Job description, responsibilities and requirements (JOB_TEXT_POLICY on the server). */
export const JOB_TEXT_POLICY: HtmlPolicy = {
  name: "job",
  tags: ["p", "br", "strong", "em", "u", "h3", "h4", "ul", "ol", "li", "a"],
  attrs: ["href"],
  // Slashes are required after http and https, as on the server: no `https:host`, no `//host`.
  uri: /^(?:https?:\/\/|mailto:)/i,
  // The server's DROP_WITH_CONTENT list; DOMPurify's own default list is kept as well.
  dropWithContent: [
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet", "svg", "math",
    "template", "noscript", "head", "title", "textarea", "select", "option", "button", "form",
    "input", "link", "meta", "base", "audio", "video", "canvas", "xml",
  ], // prettier-ignore
};

/** A link address a user may put in a job text, as the editor's link dialog and paste check it. */
export const JOB_LINK_PATTERN = JOB_TEXT_POLICY.uri;

function configOf(policy: HtmlPolicy): Config {
  const config: Config = {
    ALLOWED_TAGS: [...policy.tags],
    ALLOWED_ATTR: [...policy.attrs],
    ALLOWED_URI_REGEXP: policy.uri,
  };
  if (policy.name === "job") {
    // Stricter than the email policy (whose behaviour U48 leaves as it was): no data-*, no aria-*,
    // and the server's drop-with-content list on top of DOMPurify's own.
    config.ALLOW_DATA_ATTR = false;
    config.ALLOW_ARIA_ATTR = false;
    config.ALLOW_UNKNOWN_PROTOCOLS = false;
    config.KEEP_CONTENT = true;
    config.ADD_FORBID_CONTENTS = [...policy.dropWithContent];
  }
  return config;
}

// One DOMPurify instance per use. Hooks belong to an instance, so rendering (links open in a new tab
// without leaking the opener) and comparing (links exactly as stored) cannot disturb each other.
// eslint-disable-next-line no-control-regex -- the point is to find control characters
const HREF_CONTROL = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/;

function makePurifier(policy: HtmlPolicy, linkAttrs: boolean) {
  const purify = DOMPurify(window);
  purify.addHook("afterSanitizeAttributes", (node) => {
    if (linkAttrs && node.tagName === "A") {
      node.setAttribute("rel", "noopener noreferrer");
      node.setAttribute("target", "_blank");
    }
  });
  if (policy.name === "job") {
    // The server drops an address with a control character or a line break in it; so does this.
    purify.addHook("uponSanitizeAttribute", (_node, data) => {
      if (data.attrName === "href" && HREF_CONTROL.test(data.attrValue)) {
        data.keepAttr = false;
      }
    });
  }
  const config = configOf(policy);
  return (html: string) => purify.sanitize(html, config);
}

// What the server stores never comes near these (60,000 characters, 3,000 tags, 100 lists, depth 12);
// the guard is twice its caps. Text over them is not parsed at all (nested markup this deep is slow
// in every DOM): it is shown as plain escaped text, as the server does on read.
const GUARD_CHARS = 120_000;
const GUARD_TAGS = 3_000; // the server's cap (start tags and end tags counted apart)
const GUARD_LISTS = 200;

function tooComplex(html: string): boolean {
  if (html.length > GUARD_CHARS) return true;
  return (
    Math.max(html.match(/<[A-Za-z]/g)?.length ?? 0, html.match(/<\//g)?.length ?? 0) > GUARD_TAGS ||
    (html.match(/<(?:ul|ol)/gi)?.length ?? 0) > GUARD_LISTS
  );
}

// Counts do not bound the cost (thousands of unclosed elements nest as deep as thousands of lists, and
// the DOM can run out of stack), so a failure of the DOM is shown as plain text as well.
function guarded(html: string, clean: (html: string) => string, policy: HtmlPolicy): string {
  try {
    return clean(html);
  } catch (error) {
    if (policy.name !== "job") throw error; // the email policy behaves as it always did
    return asPlainText(html);
  }
}

function asPlainText(html: string): string {
  const text = html.slice(0, GUARD_CHARS).replace(/<[^<>]*>/g, " ");
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

const renderers = new Map<string, (html: string) => string>();
const comparers = new Map<string, (html: string) => string>();

/** `html` limited to the policy, with links set to open safely in a new tab. For display. */
export function sanitizeHtml(html: string, policy: HtmlPolicy): string {
  if (policy.name === "job" && tooComplex(html)) return asPlainText(html);
  let clean = renderers.get(policy.name);
  if (!clean) {
    clean = makePurifier(policy, true);
    renderers.set(policy.name, clean);
  }
  return guarded(html, clean, policy);
}

/** `html` limited to the policy, links exactly as stored (no rel or target). For comparing. */
export function sanitizeStored(html: string, policy: HtmlPolicy): string {
  if (policy.name === "job" && tooComplex(html)) return asPlainText(html);
  let clean = comparers.get(policy.name);
  if (!clean) {
    clean = makePurifier(policy, false);
    comparers.set(policy.name, clean);
  }
  return guarded(html, clean, policy);
}

/** Message and template HTML (the email policy). */
export function sanitizeMessageHtml(html: string): string {
  return sanitizeHtml(html, EMAIL_POLICY);
}

/** A job text, limited to the job policy, for display. */
export function sanitizeJobHtml(html: string): string {
  return sanitizeHtml(html, JOB_TEXT_POLICY);
}

// --- reading a job text -------------------------------------------------------------------

function parse(html: string): HTMLElement {
  const template = document.createElement("template");
  template.innerHTML = html;
  const holder = document.createElement("div");
  holder.append(template.content);
  return holder;
}

// The server's _INVISIBLE: whitespace and zero-width characters.
const INVISIBLE = /[\s\u200b-\u200f\u2028\u2029\u2060\ufeff]+/g;
const FLOW = new Set(["p", "h3", "h4", "ul", "ol", "li"]);

/**
 * The visible text of a (sanitised) job text, counted the way the server counts it for the
 * 20,000-character limit (`html_to_text`): paragraphs and headings are separated by a blank line,
 * list items by a line break, `<br>` is a line break.
 */
export function htmlToText(html: string): string {
  const root = parse(html);
  const blocks: Array<[kind: "li" | "p", text: string]> = [];
  let buf: string[] = [];
  let liDepth = 0;
  const flush = () => {
    const piece = buf.join("").replace(/^\n+|\n+$/g, "");
    buf = [];
    if (piece.replace(INVISIBLE, "") !== "") blocks.push([liDepth > 0 ? "li" : "p", piece]);
  };
  const walk = (node: Node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      buf.push(node.textContent ?? "");
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const name = (node as Element).tagName.toLowerCase();
    if (name === "br") {
      buf.push("\n");
      return;
    }
    const flow = FLOW.has(name);
    if (flow) {
      flush();
      if (name === "li") liDepth += 1;
    }
    node.childNodes.forEach(walk);
    if (flow) {
      flush();
      if (name === "li") liDepth = Math.max(0, liDepth - 1);
    }
  };
  root.childNodes.forEach(walk);
  flush();
  let out = "";
  let previous = "";
  for (const [kind, piece] of blocks) {
    if (out !== "" || previous !== "") out += kind === previous && kind === "li" ? "\n" : "\n\n";
    out += piece;
    previous = kind;
  }
  return out;
}

/** True when the text shows nothing: empty, `<p></p>`, `<p><br></p>`, spaces, zero-width characters. */
export function isBlankHtml(html: string): boolean {
  return htmlToText(sanitizeStored(html, JOB_TEXT_POLICY)).replace(INVISIBLE, "") === "";
}

function canonicalise(node: Node) {
  for (const child of Array.from(node.childNodes)) {
    if (child.nodeType === Node.TEXT_NODE) {
      // Whitespace only between two blocks (a pretty-printed source) carries no meaning.
      const parent = child.parentElement;
      const parentName = parent?.tagName.toLowerCase() ?? "";
      if (
        (parentName === "ul" || parentName === "ol" || parent === node) &&
        (child.textContent ?? "").trim() === ""
      ) {
        child.remove();
      }
      continue;
    }
    if (child.nodeType === Node.ELEMENT_NODE) canonicalise(child);
  }
  if (node.nodeType === Node.ELEMENT_NODE) {
    const el = node as Element;
    if (el.tagName.toLowerCase() === "li") {
      // The editor writes <li><p>text</p></li>; a stored <li>text</li> means the same.
      const kids = Array.from(el.childNodes);
      const only = kids.length === 1 ? kids[0] : null;
      if (
        only &&
        only.nodeType === Node.ELEMENT_NODE &&
        (only as Element).tagName.toLowerCase() === "p"
      ) {
        el.replaceChildren(...Array.from(only.childNodes));
      }
    }
  }
}

/**
 * A job text in one canonical form, for comparing two values ("did the user change this?"). The text
 * is cleaned with the job policy (links as stored, no rel or target), a value that shows nothing
 * becomes `""`, whitespace between blocks is dropped and `<li><p>x</p></li>` is written `<li>x</li>`.
 * Cleaning it again changes nothing, and HTML the server has cleaned compares equal to the same
 * HTML the editor writes. Never use the result as the saved value; it is only for comparing.
 */
export function normaliseHtml(html: string | null | undefined): string {
  if (!html) return "";
  const hit = normalised.get(html);
  if (hit !== undefined) return hit;
  const result = normaliseUncached(html);
  if (html.length <= 200_000) {
    if (normalised.size >= 64) normalised.delete(normalised.keys().next().value as string);
    normalised.set(html, result);
  }
  return result;
}

// The form compares its values on every keystroke; the stored value is the same each time.
const normalised = new Map<string, string>();

function normaliseUncached(html: string): string {
  const clean = sanitizeStored(html, JOB_TEXT_POLICY);
  if (htmlToText(clean).replace(INVISIBLE, "") === "") return "";
  const root = parse(clean);
  canonicalise(root);
  return root.innerHTML.trim();
}
