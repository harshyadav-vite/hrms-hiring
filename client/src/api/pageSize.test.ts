import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { PAGE_SIZES, pageSizeFor } from "./pageSize";

describe("pageSizeFor", () => {
  it("rounds up to a size the server accepts", () => {
    expect([1, 20, 25, 26, 50, 51, 100, 101, 250, 900].map(pageSizeFor)).toEqual([
      25, 25, 25, 50, 50, 100, 100, 250, 250, 250,
    ]);
  });
});

/** Page-size literals in a source text: `pageSize: 20`, `const OPTIONS_PAGE = "20"`, `set("pageSize", 20)`. */
function pageSizeLiterals(text: string): number[] {
  return [
    ...text.matchAll(/pageSize\s*[:=]\s*(?:String\()?["'`]?(\d+)/g),
    ...text.matchAll(/\bconst\s+\w*PAGE(?:_SIZE)?\s*(?::\s*\w+\s*)?=\s*["'`]?(\d+)/g),
    ...text.matchAll(/\.set\(\s*["'`][\w.]*pageSize["'`]\s*,\s*(?:String\()?["'`]?(\d+)/g),
  ].map((m) => Number(m[1]));
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [full] : [];
  });
}

describe("page size literals in the client", () => {
  it("finds the three ways a literal page size is written", () => {
    expect(pageSizeLiterals("params: { pageSize: 20 }")).toEqual([20]);
    expect(pageSizeLiterals("{ pageSize: String(30) }")).toEqual([30]);
    expect(pageSizeLiterals('const OPTIONS_PAGE = "20";')).toEqual([20]);
    expect(pageSizeLiterals("const PAGE = 10;")).toEqual([10]);
    expect(pageSizeLiterals("const PAGE_SIZE: number = 15;")).toEqual([15]);
    expect(pageSizeLiterals('qs.set("pageSize", 20)')).toEqual([20]);
    expect(pageSizeLiterals('p.set("jobs.pageSize", "40")')).toEqual([40]);
    // not page sizes
    expect(pageSizeLiterals("const MAX_PAGES = 20; const PAGE_SIZES = [25];")).toEqual([]);
  });

  it("every literal pageSize in the client is one the server accepts", () => {
    const root = path.resolve(import.meta.dirname, "..");
    const bad: string[] = [];
    for (const file of sourceFiles(root)) {
      for (const n of pageSizeLiterals(readFileSync(file, "utf8"))) {
        if (!(PAGE_SIZES as readonly number[]).includes(n)) {
          bad.push(`${path.relative(root, file)}: page size ${n}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });
});
