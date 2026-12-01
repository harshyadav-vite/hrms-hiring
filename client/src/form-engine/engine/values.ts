/**
 * Small, exact value helpers shared by every part of the engine. Line-for-line twin of
 * `server/apps/forms/engine/values.py`; the shared vectors keep the two in step. Anything that would
 * differ between JavaScript and Python (trim sets, lower-casing, string length of emoji, `\d`) is
 * spelled out here.
 */

export type Rec = Record<string, unknown>;

export function isRec(v: unknown): v is Rec {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

export function has(o: Rec, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(o, key);
}

// Fixed whitespace set (String.trim and Python str.strip differ on the rest of Unicode).
const WS = " \t\n\r\u000b\u000c   ﻿";

export function stripText(s: string): string {
  let start = 0;
  let end = s.length;
  while (start < end && WS.includes(s.charAt(start))) start += 1;
  while (end > start && WS.includes(s.charAt(end - 1))) end -= 1;
  return s.slice(start, end);
}

/** Line breaks become LF, then the fixed whitespace set is trimmed from both ends. */
export function normText(s: string): string {
  return stripText(s.replace(/\r\n/g, "\n").replace(/\r/g, "\n"));
}

export function asciiLower(s: string): string {
  return s.replace(/[A-Z]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 32));
}

/** Length in code points (String.length counts UTF-16 units, Python counts code points). */
export function textLen(s: string): number {
  return Array.from(s).length;
}

export function isNumber(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function isInt(v: unknown): v is number {
  return isNumber(v) && Number.isInteger(v);
}

const NUMBER_TEXT_LIMITED = /^-?[0-9]{1,15}(?:\.[0-9]{1,15})?$/;
const ISO_DATE = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;

/** A finite number, or numeric text such as "5" / "-2.50" (at most 15+15 digits); else null. */
export function coerceNumber(v: unknown): number | null {
  if (isNumber(v)) return v;
  if (typeof v === "string") {
    const t = stripText(v);
    if (NUMBER_TEXT_LIMITED.test(t)) return Number(t);
  }
  return null;
}

/** Decimal places of the shortest representation (exponent form handled). */
export function decimalsOf(x: number): number {
  if (Number.isInteger(x)) return 0;
  const [mantissa = "", exp = ""] = String(x).split("e");
  const frac = mantissa.includes(".") ? (mantissa.split(".")[1] ?? "") : "";
  const places = frac.replace(/0+$/, "").length - (exp ? Number(exp) : 0);
  return Math.max(0, places);
}

export function isIsoDate(s: unknown): s is string {
  if (typeof s !== "string") return false;
  const m = ISO_DATE.exec(s);
  if (!m) return false;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (y < 1 || mo < 1 || mo > 12 || d < 1) return false;
  const leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1] ?? 0;
  return d <= days;
}

// Regex sources shared with the Python side (anchored here). ASCII only.
const EMAIL = /^(?:[^ \t\r\n\f\v@]+@[^ \t\r\n\f\v@]+\.[^ \t\r\n\f\v@]+)$/;
const URL_RE =
  /^(?:https?:\/\/(?:[a-z0-9-]+\.)+[a-z0-9-]+(?::[0-9]{1,5})?(?:[/?#][^ \t\r\n\f\v]*)?)$/i;
const NUMBER_TEXT = /^(?:-?[0-9]+(?:\.[0-9]+)?)$/;

export function isEmail(s: string): boolean {
  return textLen(s) <= 254 && EMAIL.test(s);
}

export function isUrl(s: string): boolean {
  return URL_RE.test(s);
}

export function isNumberText(s: string): boolean {
  return NUMBER_TEXT.test(s);
}

export function urlHost(s: string): string {
  let rest = s.slice(s.indexOf("://") + 3);
  for (let i = 0; i < rest.length; i += 1) {
    if (":/?#".includes(rest.charAt(i))) {
      rest = rest.slice(0, i);
      break;
    }
  }
  return asciiLower(rest);
}

export function hostMatches(host: string, hint: string): boolean {
  let h = asciiLower(stripText(hint));
  if (h.startsWith("www.")) h = h.slice(4);
  return host === h || host.endsWith(`.${h}`);
}

// ---- author-supplied regular expressions ----

const PATTERN_MAX = 200;
const PATTERN_GROUP = /(?<!\\)\((?!\?[:=!])\?/;
const PATTERN_NESTED = /(?<!\\)\([^()]*[+*][^()]*\)[+*{]/;
const PATTERN_POSSESSIVE = /(?<!\\)[*+?}]\+/;
const PATTERN_ESCAPE = /\\[AZzGpPkK]/;

/** True when the pattern is outside the subset both engines accept. */
export function patternProblem(p: string): boolean {
  if (textLen(p) > PATTERN_MAX) return true;
  if (
    PATTERN_GROUP.test(p) ||
    PATTERN_NESTED.test(p) ||
    PATTERN_POSSESSIVE.test(p) ||
    PATTERN_ESCAPE.test(p)
  ) {
    return true;
  }
  try {
    new RegExp(p);
  } catch {
    return true;
  }
  return false;
}

export function patternSearch(p: string, s: string): boolean {
  try {
    return new RegExp(p).test(s);
  } catch {
    return false;
  }
}
