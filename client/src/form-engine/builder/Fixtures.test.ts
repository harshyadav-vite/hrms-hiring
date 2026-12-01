import { describe, expect, it } from "vitest";
import type { FormSchema } from "../schema";
import { validateSchema } from "../engine/validateSchema";
import { checkSchema, checkSchemaFull } from "./check";
import { structuralErrors } from "./contract";
import { defaultApplicationSchema, emptyChecklistSchema } from "./defaults";
import { flatQuestions } from "./ops";
import { createBuilderStore } from "./store";

// Schemas produced by five representative builds (generateFixtures.test.ts). U13 will also run U07's
// `validateSchema` over exactly these files.
const files = import.meta.glob<FormSchema>("./__fixtures__/*.json", { eager: true, import: "default" });
const entries = Object.entries(files).sort(([a], [b]) => a.localeCompare(b));

describe("builder fixtures satisfy the CONTRACTS section 7 structural rules", () => {
  it("has the five representative builds", () => {
    expect(entries.map(([p]) => p.split("/").pop())).toEqual([
      "application-background.json",
      "application-default.json",
      "application-logic-knockout.json",
      "application-pay-and-files.json",
      "checklist-documents.json",
    ]);
  });

  it.each(entries)("%s", (_path, schema) => {
    expect(structuralErrors(schema)).toEqual([]);
    expect(checkSchema(schema).errors).toBe(0);
    expect(checkSchemaFull(schema).errors).toBe(0);
    expect(validateSchema(schema)).toEqual([]); // U07's validator accepts exactly what the builder produced
    // loading it into the builder changes nothing
    const store = createBuilderStore({ value: schema, kind: schema.kind });
    expect(store.getState().schema).toBe(schema);
  });

  it("cover every question type and both kinds", () => {
    const types = new Set(entries.flatMap(([, s]) => flatQuestions(s).map((q) => q.type)));
    for (const t of ["short_text", "paragraph", "multiple_choice", "checkboxes", "yes_no", "number", "date", "linear_scale", "file", "link", "education", "experience", "compensation"]) {
      expect(types.has(t as never)).toBe(true);
    }
    expect(new Set(entries.map(([, s]) => s.kind))).toEqual(new Set(["application", "checklist"]));
  });

  it("the checker rejects what the contract forbids", () => {
    const bad = defaultApplicationSchema();
    expect(structuralErrors(bad)).toEqual([]);
    const broken: FormSchema = {
      ...bad,
      sections: [
        bad.sections[0]!,
        { id: "s_bad", title: "", items: [{ id: "q_x", type: "compensation", label: "", required: false, pii: "none" }] },
      ],
    };
    const errors = structuralErrors(broken).join(" | ");
    expect(errors).toMatch(/bad section id/);
    expect(errors).toMatch(/bad question id/);
    expect(errors).toMatch(/compensation must be sensitive_pii/);
    expect(structuralErrors({ ...emptyChecklistSchema(), sections: [{ id: "sdefault", title: "x", items: [] }] }).join()).toMatch(/no default block/);
  });
});
