import { describe, expect, it } from "vitest";
import { linkAddress } from "./link";
import {
  MAX_DEPTH,
  MAX_LISTS,
  MAX_TEXT,
  TOO_DEEP,
  TOO_LONG,
  TOO_MUCH_FORMATTING,
  richTextProblem,
  richTextStats,
} from "./limits";

describe("richTextProblem (mirrors the server's caps)", () => {
  it("accepts ordinary text and empty values", () => {
    expect(richTextProblem("")).toBeNull();
    expect(richTextProblem(null)).toBeNull();
    expect(richTextProblem("<h3>T</h3><p>x</p><ul><li><p>a</p></li></ul>")).toBeNull();
  });

  it("counts visible characters, not markup, against 20,000", () => {
    const fits = `<p>${"a".repeat(MAX_TEXT)}</p>`;
    expect(richTextProblem(fits)).toBeNull();
    expect(richTextProblem(`<p>${"a".repeat(MAX_TEXT + 1)}</p>`)).toBe(TOO_LONG);
    // markup does not count as text: many bold words under the character cap stay fine
    expect(richTextProblem(`<p>${"<strong>a</strong> ".repeat(1000)}</p>`)).toBeNull();
  });

  it("counts a paragraph break as two characters, like the server", () => {
    const half = "a".repeat(MAX_TEXT / 2 - 1);
    expect(richTextStats(`<p>${half}</p><p>${half}</p>`).chars).toBe(MAX_TEXT - 2 + 2);
    expect(richTextProblem(`<p>${half}</p><p>${half}a</p>`)).toBe(TOO_LONG);
  });

  it("refuses more than 60,000 characters of HTML, 3,000 tags and 100 lists", () => {
    expect(richTextProblem(`<p>${"a".repeat(60_001)}</p>`)).toBe(TOO_MUCH_FORMATTING);
    expect(richTextProblem("<p><strong>a</strong></p>".repeat(1600))).toBe(TOO_MUCH_FORMATTING);
    expect(richTextProblem("<ul><li>a</li></ul>".repeat(MAX_LISTS))).toBeNull();
    expect(richTextProblem("<ul><li>a</li></ul>".repeat(MAX_LISTS + 1))).toBe(TOO_MUCH_FORMATTING);
  });

  it("does not parse a pile of nested lists", () => {
    const started = Date.now();
    expect(richTextProblem("<ul>".repeat(5000))).toBe(TOO_MUCH_FORMATTING);
    expect(Date.now() - started).toBeLessThan(1000);
  });

  it("warns when nesting is deeper than the server keeps", () => {
    const nest = (n: number) => "<ul><li>".repeat(n) + "x" + "</li></ul>".repeat(n);
    expect(richTextProblem(nest(MAX_DEPTH / 2))).toBeNull();
    expect(richTextProblem(nest(MAX_DEPTH / 2 + 1))).toBe(TOO_DEEP);
  });
});

describe("linkAddress", () => {
  it("accepts http, https and mailto, and completes bare domains and emails", () => {
    expect(linkAddress("https://example.com/a?b=1")).toEqual({ href: "https://example.com/a?b=1" });
    expect(linkAddress(" http://example.com ")).toEqual({ href: "http://example.com" });
    expect(linkAddress("mailto:hr@example.com")).toEqual({ href: "mailto:hr@example.com" });
    expect(linkAddress("example.com/jobs")).toEqual({ href: "https://example.com/jobs" });
    expect(linkAddress("hr@example.com")).toEqual({ href: "mailto:hr@example.com" });
  });

  it.each([
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    " javascript:alert(1)",
    "java\tscript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:x",
    "file:///etc/passwd",
    "ftp://example.com",
    "tel:12345",
    "//example.com",
    "/relative",
    "#frag",
    "https://",
    "https:example.com",
    "not an address",
    "",
  ])("refuses %j", (raw) => {
    const r = linkAddress(raw);
    expect(r.error, raw).toBeTruthy();
    expect(r.href).toBeUndefined();
  });
});

describe("depth ignores void elements and the answer is remembered", () => {
  it("a <br> is not a level of nesting", () => {
    const nest = (n: number) => "<ul><li>".repeat(n) + "a<br>b" + "</li></ul>".repeat(n);
    expect(richTextStats(nest(5)).depth).toBe(10); // ul + li per level, br adds none
    expect(richTextProblem(nest(5))).toBeNull();
  });

  it("returns the same answer for the same value", () => {
    const v = `<p>${"a".repeat(MAX_TEXT + 1)}</p>`;
    expect(richTextProblem(v)).toBe(richTextProblem(v));
  });
});
