import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * `schema.ts` must stay byte-identical to the TypeScript block in CONTRACTS section 7 (the orchestrator
 * owns changes, via a CONTRACT-REQUEST). A formatter run from the wrong directory once rewrote it
 * (`prettier` only honours client/.prettierignore when started inside client/), so this pins its hash.
 * If you are asked to change the contract, update the hash together with CONTRACTS.
 * U55 (16-12-2026) added `OptionSource`, `Question.optionSource` and `Question.degreeSuggestions` (CONTRACTS section 7 block to follow).
 */
const EXPECTED_SHA256 = "1f6e1349feba1c0194e40801c4fb382f18a4bb705254426867da7c6c1000db71";

describe("form schema contract", () => {
  it("schema.ts is unchanged (line endings ignored)", () => {
    const file = resolve(import.meta.dirname, "schema.ts");
    const text = readFileSync(file, "utf8").replace(/\r/g, "");
    expect(createHash("sha256").update(text).digest("hex")).toBe(EXPECTED_SHA256);
  });
});
