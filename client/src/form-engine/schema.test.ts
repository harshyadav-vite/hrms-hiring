import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * `schema.ts` must stay byte-identical to the TypeScript block in CONTRACTS section 7 (the orchestrator
 * owns changes, via a CONTRACT-REQUEST). A formatter run from the wrong directory once rewrote it
 * (`prettier` only honours client/.prettierignore when started inside client/), so this pins its hash.
 * If you are asked to change the contract, update the hash together with CONTRACTS.
 */
const EXPECTED_SHA256 = "49eda211b324fc7d1911ee8a3cf8bb1aacf8bc110102e0e03eccb975447b7396";

describe("form schema contract", () => {
  it("schema.ts is unchanged (line endings ignored)", () => {
    const file = resolve(import.meta.dirname, "schema.ts");
    const text = readFileSync(file, "utf8").replace(/\r/g, "");
    expect(createHash("sha256").update(text).digest("hex")).toBe(EXPECTED_SHA256);
  });
});
