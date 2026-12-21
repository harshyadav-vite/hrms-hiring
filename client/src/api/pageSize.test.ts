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

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [full] : [];
  });
}

describe("page size literals in the client", () => {
  it("every literal pageSize sent to the API is one the server accepts", () => {
    const root = path.resolve(import.meta.dirname, "..");
    const bad: string[] = [];
    for (const file of sourceFiles(root)) {
      const text = readFileSync(file, "utf8");
      for (const m of text.matchAll(/pageSize\s*[:=]\s*(?:String\()?["'`]?(\d+)/g)) {
        if (!(PAGE_SIZES as readonly number[]).includes(Number(m[1]))) {
          bad.push(`${path.relative(root, file)}: pageSize ${m[1]}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });
});
