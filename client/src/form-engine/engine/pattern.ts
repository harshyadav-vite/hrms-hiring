import { textLen } from "./values";

/**
 * Author-supplied regular expressions: one dialect that Python `re` and JavaScript RegExp (`u` flag)
 * read the same and that cannot run away. Twin of `server/apps/forms/engine/pattern.py`; read the
 * header there for the rules (no quantified groups, at most 2 flexible quantifiers, whitelisted
 * escapes, `.` and `\s` rewritten to explicit sets, sequenced alternations capped at a product of 64
 * branches, answers over 500 characters never scanned). The browser has no search timeout; the
 * server adds one (the `regex` module, 50 ms) as defence in depth.
 */
export const PATTERN_MAX = 200;
export const PATTERN_FLEXIBLE_MAX = 2;
export const PATTERN_INPUT_MAX = 500;
const REPEAT_MAX = 1000;
export const PATTERN_ALTERNATION_PRODUCT_MAX = 64;

const SYNTAX = "^$\\.*+?()[]{}|/";
const CLASS_SYNTAX = "^$\\.*+?()[]{}|/-";
const QUANT = /^\{([0-9]+)(?:(,)([0-9]*))?\}/;
const SPACE_SET = " \\t\\n\\r\\f\\v";

function rewriteClass(p: string, i: number): [string, number] | null {
  const n = p.length;
  let j = i + 1;
  let neg = false;
  if (j < n && p.charAt(j) === "^") {
    neg = true;
    j += 1;
  }
  const tokens: [string, string][] = [];
  let first = true;
  for (;;) {
    if (j >= n) return null;
    const ch = p.charAt(j);
    if (ch === "]") {
      if (first) return null;
      break;
    }
    if (ch === "\\") {
      const e = j + 1 < n ? p.charAt(j + 1) : "";
      if ("dDwW".includes(e) && e !== "") tokens.push(["set", `\\${e}`]);
      else if (e === "s") tokens.push(["set", SPACE_SET]);
      else if ("nrtfv".includes(e) && e !== "") tokens.push(["chr", `\\${e}`]);
      else if (e !== "" && CLASS_SYNTAX.includes(e)) tokens.push(["chr", `\\${e}`]);
      else return null;
      j += 2;
    } else {
      if (ch === "[") return null;
      if ("&|~-".includes(ch) && j + 1 < n && p.charAt(j + 1) === ch) return null;
      tokens.push([ch === "-" ? "dash" : "chr", ch]);
      j += 1;
    }
    first = false;
  }
  for (let k = 1; k < tokens.length - 1; k += 1) {
    if (tokens[k]?.[0] !== "dash") continue;
    if (tokens[k - 1]?.[0] === "set" || tokens[k + 1]?.[0] === "set") return null;
  }
  return [`[${neg ? "^" : ""}${tokens.map((t) => t[1]).join("")}]`, j + 1];
}

function translate(p: string): string | null {
  if (textLen(p) > PATTERN_MAX) return null;
  const out: string[] = [];
  const n = p.length;
  let i = 0;
  let flexible = 0;
  let depth = 0;
  const branches = [1]; // branch count of the open groups; [0] is the whole pattern
  const alternating: number[] = []; // branch counts of every group that has a `|`
  let atom: "none" | "char" | "group" | "assert" | "quant" = "none";
  while (i < n) {
    const c = p.charAt(i);
    if (c === "\\") {
      const e = i + 1 < n ? p.charAt(i + 1) : "";
      if (e === "s") out.push(`[${SPACE_SET}]`);
      else if (e === "S") out.push(`[^${SPACE_SET}]`);
      else if (e !== "" && "dDwWnrtfvbB".includes(e)) out.push(`\\${e}`);
      else if (e !== "" && SYNTAX.includes(e)) out.push(`\\${e}`);
      else return null;
      atom = e === "b" || e === "B" ? "assert" : "char";
      i += 2;
    } else if (c === "[") {
      const res = rewriteClass(p, i);
      if (!res) return null;
      out.push(res[0]);
      i = res[1];
      atom = "char";
    } else if (c === "(") {
      if (p.startsWith("(?", i)) {
        const kind = p.slice(i + 2, i + 3);
        if (kind !== ":" && kind !== "=" && kind !== "!") return null;
        out.push(p.slice(i, i + 3));
        i += 3;
      } else {
        out.push("(");
        i += 1;
      }
      depth += 1;
      branches.push(1);
      atom = "none";
    } else if (c === ")") {
      if (depth === 0) return null;
      depth -= 1;
      if ((branches[branches.length - 1] ?? 1) > 1)
        alternating.push(branches[branches.length - 1] ?? 1);
      branches.pop();
      out.push(")");
      i += 1;
      atom = "group";
    } else if (c === "*" || c === "+" || c === "?") {
      if (atom !== "char") return null;
      flexible += 1;
      out.push(c);
      i += 1;
      if (i < n && p.charAt(i) === "?") {
        out.push("?");
        i += 1;
      } else if (i < n && p.charAt(i) === "+") return null;
      atom = "quant";
    } else if (c === "{") {
      const m = QUANT.exec(p.slice(i));
      if (!m || atom !== "char") return null;
      const lo = Number(m[1]);
      let hi: number | null;
      if (m[2] === undefined) hi = lo;
      else if (m[3] === "") hi = null;
      else hi = Number(m[3]);
      if (lo > REPEAT_MAX || (hi !== null && (hi > REPEAT_MAX || hi < lo))) return null;
      if (hi === null || hi > lo) flexible += 1;
      out.push(m[0]);
      i += m[0].length;
      if (i < n && p.charAt(i) === "?") {
        out.push("?");
        i += 1;
      } else if (i < n && p.charAt(i) === "+") return null;
      atom = "quant";
    } else if (c === "}" || c === "]") {
      return null;
    } else if (c === ".") {
      out.push("[^\\n]");
      i += 1;
      atom = "char";
    } else if (c === "^" || c === "$") {
      out.push(c);
      i += 1;
      atom = "assert";
    } else if (c === "|") {
      branches[branches.length - 1] = (branches[branches.length - 1] ?? 1) + 1;
      out.push("|");
      i += 1;
      atom = "none";
    } else {
      // a literal character; astro-plane characters are one unit under the `u` flag
      const cp = p.codePointAt(i) ?? 0;
      const ch = String.fromCodePoint(cp);
      out.push(ch);
      i += ch.length;
      atom = "char";
    }
  }
  if ((branches[0] ?? 1) > 1) alternating.push(branches[0] ?? 1);
  if (depth !== 0 || flexible > PATTERN_FLEXIBLE_MAX) return null;
  // sequenced alternations multiply their branches: (a|a)(a|a)... is 2^k
  if (
    alternating.length > 1 &&
    alternating.reduce((a, b) => a * b, 1) > PATTERN_ALTERNATION_PRODUCT_MAX
  ) {
    return null;
  }
  return out.join("");
}

const cache = new Map<string, RegExp | null>();

export function compilePattern(p: string): RegExp | null {
  const hit = cache.get(p);
  if (hit !== undefined) return hit;
  const translated = translate(p);
  let compiled: RegExp | null = null;
  if (translated !== null) {
    try {
      compiled = new RegExp(translated, "u");
    } catch {
      compiled = null;
    }
  }
  if (cache.size > 512) cache.clear();
  cache.set(p, compiled);
  return compiled;
}

/** True when the pattern is outside the shared, safe dialect. */
export function patternProblem(p: string): boolean {
  return compilePattern(p) === null;
}

/** Unanchored search. Answers longer than 500 characters never match (and are never scanned). */
export function patternSearch(p: string, s: string): boolean {
  const compiled = compilePattern(p);
  if (compiled === null || textLen(s) > PATTERN_INPUT_MAX) return false;
  return compiled.test(s);
}
