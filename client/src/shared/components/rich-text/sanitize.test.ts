import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  EMAIL_POLICY,
  JOB_TEXT_POLICY,
  htmlToText,
  isBlankHtml,
  normaliseHtml,
  sanitizeHtml,
  sanitizeStored,
} from "./sanitize";
import samples from "./__fixtures__/server-job-text-samples.json";

// The vector table is the server's own file (one table, run on both sides). If the file moves, this
// test must fail loudly rather than pass on nothing.
const vectorFile = resolve(
  import.meta.dirname,
  "../../../../../server/core/tests/data/job_text_xss_vectors.json",
);
const VECTORS = JSON.parse(readFileSync(vectorFile, "utf8")) as {
  forbidden: string[];
  vectors: Array<{ name: string; input: string }>;
};

const compact = (value: string) =>
  // eslint-disable-next-line no-control-regex -- the point is to find control characters
  value.replace(/[\s\u0000-\u0020\u200b-\u200f]+/g, "").toLowerCase();

const KNOWN_PARSER_DIFFERENCES = ["<noscript><p title=", "<scr\u0000ipt>"];

interface ServerSample {
  input: string;
  server: string;
  text: string;
  blank: boolean;
}
const SERVER = samples as ServerSample[];

describe("job policy: the server's XSS vector table", () => {
  it("has the vectors", () => {
    expect(VECTORS.vectors.length).toBeGreaterThanOrEqual(60);
    expect(VECTORS.forbidden).toContain("<script");
  });

  it.each(VECTORS.vectors.map((v) => [v.name, v.input]))(
    "%s",
    (_name, input) => {
      for (const fn of [
        (h: string) => sanitizeHtml(h, JOB_TEXT_POLICY),
        (h: string) => sanitizeStored(h, JOB_TEXT_POLICY),
      ]) {
        const out = fn(input as string);
        const flat = compact(out);
        for (const needle of VECTORS.forbidden) expect(flat, out).not.toContain(needle);
        // Only the allowed tags, and no attribute except a[href] (+ rel/target on rendering).
        const holder = document.createElement("div");
        holder.innerHTML = out;
        for (const el of Array.from(holder.querySelectorAll("*"))) {
          const name = el.tagName.toLowerCase();
          expect(JOB_TEXT_POLICY.tags, out).toContain(name);
          for (const attr of Array.from(el.attributes)) {
            expect(name, out).toBe("a");
            if (attr.name === "href") expect(attr.value, out).toMatch(/^(https?:\/\/|mailto:)/i);
            else expect(["rel", "target"], out).toContain(attr.name);
          }
        }
      }
      // Idempotent, as the server's output is.
      const once = sanitizeStored(input as string, JOB_TEXT_POLICY);
      expect(sanitizeStored(once, JOB_TEXT_POLICY)).toBe(once);
    },
    180_000,
  ); // the "deeply nested" vector is slow in jsdom on a busy PC

  it("the email policy is as strict on the same vectors (script, handlers, schemes)", () => {
    for (const v of VECTORS.vectors) {
      const flat = compact(sanitizeHtml(v.input, EMAIL_POLICY));
      for (const needle of ["<script", "javascript:", "vbscript:", "onerror", "<iframe", "<svg"]) {
        expect(flat, v.name).not.toContain(needle);
      }
    }
  });
});

describe("job policy: links", () => {
  it("rendered links open safely, stored links carry no rel or target", () => {
    const html = '<p><a href="https://x.test/a" target="_self" rel="x" onclick="a()">go</a></p>';
    const shown = sanitizeHtml(html, JOB_TEXT_POLICY);
    expect(shown).toContain('rel="noopener noreferrer"');
    expect(shown).toContain('target="_blank"');
    expect(shown).not.toContain("onclick");
    expect(sanitizeStored(html, JOB_TEXT_POLICY)).toBe('<p><a href="https://x.test/a">go</a></p>');
  });

  it("keeps http, https and mailto and drops every other address (the link text stays)", () => {
    for (const ok of ["https://x.test", "http://x.test", "mailto:hr@x.test", "HTTPS://X.TEST"]) {
      expect(sanitizeStored(`<a href="${ok}">t</a>`, JOB_TEXT_POLICY)).toContain("href=");
    }
    for (const bad of [
      "javascript:alert(1)",
      " JaVa\tScRiPt:alert(1)",
      "java&#x0A;script:alert(1)",
      "&#106;avascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "vbscript:x",
      "/relative",
      "//host/x",
      "#frag",
      "tel:123",
      "ftp://x.test",
      "https:host",
      "https://x.test/a\nb",
    ]) {
      const out = sanitizeStored(`<p><a href="${bad}">t</a></p>`, JOB_TEXT_POLICY);
      expect(out, bad).toBe("<p><a>t</a></p>");
    }
  });
});

describe("parity with the server's cleaned output", () => {
  it("has the samples", () => expect(SERVER.length).toBeGreaterThan(70));

  it.each(SERVER.map((s, i) => [i, s.input.slice(0, 60), s]))(
    "text and blankness of #%i %s",
    (_i, _name, sample) => {
      const s = sample as ServerSample;
      // The text the server counts is the text the client counts, on what the server stored...
      expect(htmlToText(s.server)).toBe(s.text);
      expect(isBlankHtml(s.server)).toBe(s.blank);
      // ...and on what the client's own pass makes of the raw input.
      // Two hostile inputs are read differently by the two parsers (the text left is harmless):
      // a <noscript> whose attribute hides a tag (jsdom parses it as scripting-disabled), and the
      // unknown tag "<scr ipt>", whose text the server drops and DOMPurify keeps as plain text.
      if (KNOWN_PARSER_DIFFERENCES.some((k) => s.input.startsWith(k))) return;
      const own = sanitizeStored(s.input, JOB_TEXT_POLICY);
      expect(isBlankHtml(own)).toBe(s.blank);
    },
  );

  it.each(SERVER.map((s, i) => [i, s.input.slice(0, 60), s]))(
    "normaliseHtml of server output is stable and agrees with the client pass #%i %s",
    (_i, _name, sample) => {
      const s = sample as ServerSample;
      const n = normaliseHtml(s.server);
      expect(normaliseHtml(n)).toBe(n);
      if (s.blank) expect(n).toBe("");
      // Cleaning the raw input in the browser or on the server gives the same document for
      // everything the editor can produce (checked on the non-hostile samples below).
    },
  );

  it("agrees with the server on the editor's own output", () => {
    const editorLike = SERVER.filter((s) => s.input === s.server && s.server !== "");
    expect(editorLike.length).toBeGreaterThan(5);
    for (const s of editorLike) {
      expect(normaliseHtml(s.input), s.input).toBe(normaliseHtml(s.server));
      expect(sanitizeStored(s.input, JOB_TEXT_POLICY), s.input).toBe(s.server);
    }
  });
});

describe("normaliseHtml", () => {
  it("makes empty-looking values empty", () => {
    for (const blank of [
      "",
      "  ",
      "<p></p>",
      "<p> </p>",
      "<p><br></p><p><br></p>",
      "<p>&nbsp;</p>",
      "<p>\u200b</p>",
      "<script>alert(1)</script>",
    ]) {
      expect(normaliseHtml(blank), blank).toBe("");
    }
    expect(normaliseHtml(null)).toBe("");
    expect(normaliseHtml(undefined)).toBe("");
  });

  it("ignores whitespace between blocks and the editor's <li><p> wrapper", () => {
    expect(normaliseHtml("<p>a</p>\n<ul>\n  <li><p>x</p></li>\n</ul>\n")).toBe(
      normaliseHtml("<p>a</p><ul><li>x</li></ul>"),
    );
  });

  it("ignores rel and target on links, and keeps real differences", () => {
    expect(
      normaliseHtml('<p><a href="https://a.test" target="_blank" rel="noopener">x</a></p>'),
    ).toBe(normaliseHtml('<p><a href="https://a.test">x</a></p>'));
    expect(normaliseHtml("<p>a</p>")).not.toBe(normaliseHtml("<p>b</p>"));
    expect(normaliseHtml("<p>a</p><p></p><p>b</p>")).not.toBe(normaliseHtml("<p>a</p><p>b</p>"));
    expect(normaliseHtml("<p><strong>a</strong></p>")).not.toBe(normaliseHtml("<p>a</p>"));
  });

  it("is idempotent on every vector", () => {
    for (const v of VECTORS.vectors) {
      const n = normaliseHtml(v.input);
      expect(normaliseHtml(n), v.name).toBe(n);
    }
  });
});

describe("htmlToText counts like the server", () => {
  it("separates paragraphs by two characters, list items by one, br by one", () => {
    expect(htmlToText("<p>ab</p><p>cd</p>")).toBe("ab\n\ncd");
    expect(htmlToText("<ul><li>a</li><li>b</li></ul>")).toBe("a\nb");
    expect(htmlToText("<p>a<br>b</p>")).toBe("a\nb");
    expect(htmlToText("<h3>T</h3><p>x</p>")).toBe("T\n\nx");
  });
});

describe("hostile cost is bounded (SafeHtml cannot be crashed or stalled)", () => {
  it("shows markup past the server's tag cap as plain text, quickly", () => {
    const started = Date.now();
    const out = sanitizeHtml("<b a=1>".repeat(2000) + "<p>x".repeat(2000), JOB_TEXT_POLICY);
    expect(out).not.toContain("<b");
    expect(Date.now() - started).toBeLessThan(2000);
  });

  it("does not throw on thousands of nested elements; falls back to plain text", () => {
    for (const tag of ["div", "em", "blockquote"]) {
      const html = `<${tag}>`.repeat(2900) + "deep" + `</${tag}>`.repeat(2900);
      const out = sanitizeHtml(html, JOB_TEXT_POLICY);
      expect(out).toContain("deep");
      expect(out).not.toContain("<div");
    }
  }, 120_000);

  it("drops an address with a line or paragraph separator in it, like the server", () => {
    for (const sep of [" ", " "]) {
      expect(
        sanitizeStored(`<p><a href="https://x.test/a${sep}b">t</a></p>`, JOB_TEXT_POLICY),
      ).toBe("<p><a>t</a></p>");
    }
  });
});
