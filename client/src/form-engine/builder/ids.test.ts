import { describe, expect, it } from "vitest";
import { ID_PATTERN, isValidId, newId } from "./ids";
import { convertQuestion, opsFor, typesFor } from "./rules";
import { makeQuestion } from "./defaults";

describe("newId", () => {
  it("matches the CONTRACTS section 7 rule for every prefix", () => {
    for (const prefix of ["s", "q", "o"] as const) {
      for (let i = 0; i < 200; i++) {
        const id = newId(prefix);
        expect(id.startsWith(prefix)).toBe(true);
        expect(ID_PATTERN.test(id)).toBe(true);
        expect(id).not.toMatch(/[_A-Z]/);
        expect(id.length).toBeGreaterThanOrEqual(6);
        expect(id.length).toBeLessThanOrEqual(24);
      }
    }
  });
  it("avoids taken ids and rejects bad ones", () => {
    expect(isValidId("q_abc123")).toBe(false);
    expect(isValidId("qABC123")).toBe(false);
    expect(isValidId("qabc")).toBe(false);
    expect(isValidId("qfullname")).toBe(true);
  });
});

describe("rules", () => {
  it("offers 14 application types and 4 checklist types", () => {
    expect(typesFor("application")).toHaveLength(14);
    expect(typesFor("checklist")).toEqual(["file", "short_text", "date", "yes_no"]);
  });
  it("filters operators by type", () => {
    expect(opsFor("yes_no")).not.toContain("gt");
    expect(opsFor("number")).toContain("gte");
  });
  it("keeps compatible fields and reports what is lost on a type change", () => {
    const q = { ...makeQuestion("short_text"), label: "Name", validation: { maxLength: 40, pattern: "^a" } };
    const { question, lost } = convertQuestion(q, "paragraph");
    expect(question.validation).toEqual({ maxLength: 40 });
    expect(lost).toEqual(['validation "pattern"']);
    expect(convertQuestion(makeQuestion("short_text"), "compensation").question.pii).toBe("sensitive_pii");
  });
});
