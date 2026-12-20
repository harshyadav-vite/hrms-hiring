import { htmlToText, sanitizeStored, JOB_TEXT_POLICY } from "./sanitize";

/**
 * Limits of a job text. They mirror the server (`apps/jobs/services/update_job.py` and
 * `core/html_sanitizer.py` JOB_TEXT_POLICY), so the editor can stop or warn before a save would
 * come back as a 400. The server stays the authority.
 */
export const MAX_TEXT = 20_000; // visible characters (html_to_text)
export const MAX_HTML = 60_000; // characters of stored HTML, also the most that is parsed at all
export const MAX_TAGS = 3_000; // start tags, and end tags, counted apart (the larger count)
export const MAX_LISTS = 100; // <ul> and <ol> in one text
export const MAX_DEPTH = 12; // deeper tags are dropped by the server (their text stays)

export const TOO_LONG = `Keep this under ${MAX_TEXT.toLocaleString("en-IN")} characters.`;
export const TOO_MUCH_FORMATTING = "This text has too much formatting; simplify it.";
export const TOO_DEEP = `Lists and formatting are nested too deeply (at most ${MAX_DEPTH} levels). Move some items out.`;

export interface RichTextStats {
  /** Visible characters, as the server counts them. */
  chars: number;
  /** Characters of HTML. */
  htmlChars: number;
  tags: number;
  lists: number;
  depth: number;
}

function depthOf(root: Element): number {
  let deepest = 0;
  const walk = (el: Element, depth: number) => {
    // A void element (<br>) holds nothing and the server does not count it in its depth.
    if (el.tagName.toLowerCase() === "br") return;
    deepest = Math.max(deepest, depth);
    for (const child of Array.from(el.children)) walk(child, depth + 1);
  };
  for (const child of Array.from(root.children)) walk(child, 1);
  return deepest;
}

const countOf = (html: string, re: RegExp) => (html.match(re) ?? []).length;

/** Counts that need no parsing: what the server refuses before it parses anything. */
function rawCounts(html: string) {
  return {
    htmlChars: html.length,
    tags: Math.max(countOf(html, /<[A-Za-z]/g), countOf(html, /<\//g)),
    lists: countOf(html, /<(?:ul|ol)/gi),
  };
}

/** Numbers the limits are checked against, for `html` as the editor writes it. */
export function richTextStats(html: string): RichTextStats {
  const clean = sanitizeStored(html, JOB_TEXT_POLICY);
  const holder = document.createElement("div");
  holder.innerHTML = clean;
  const raw = rawCounts(html);
  return {
    chars: Array.from(htmlToText(clean)).length, // code points, as Python counts them
    htmlChars: Math.max(raw.htmlChars, clean.length),
    tags: raw.tags,
    lists: raw.lists,
    depth: depthOf(holder),
  };
}

// The schema and the field both ask on every keystroke, and the stored value never changes: the
// answer is remembered by value (a few entries; values over 200,000 characters are not kept).
const remembered = new Map<string, string | null>();

/** The first limit `html` breaks, as a sentence for the user, or null. */
export function richTextProblem(html: string | null | undefined): string | null {
  if (!html) return null;
  const hit = remembered.get(html);
  if (hit !== undefined) return hit;
  const result = problemOf(html);
  if (html.length <= 200_000) {
    if (remembered.size >= 32) remembered.delete(remembered.keys().next().value as string);
    remembered.set(html, result);
  }
  return result;
}

function problemOf(html: string): string | null {
  // The server refuses these before it parses anything, and so does this: a pile of thousands of
  // nested lists never reaches the DOM.
  const raw = rawCounts(html);
  if (raw.htmlChars > MAX_HTML || raw.tags > MAX_TAGS || raw.lists > MAX_LISTS) {
    return TOO_MUCH_FORMATTING;
  }
  const s = richTextStats(html);
  if (s.chars > MAX_TEXT) return TOO_LONG;
  if (s.htmlChars > MAX_HTML) return TOO_MUCH_FORMATTING;
  if (s.depth > MAX_DEPTH) return TOO_DEEP;
  return null;
}
