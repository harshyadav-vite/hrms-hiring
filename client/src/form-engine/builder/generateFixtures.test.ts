// One-off generator for `__fixtures__/*.json` (run with U08_WRITE_FIXTURES=1). The committed files are
// what Fixtures.test.ts checks; U13 later runs U07's `validateSchema` over them too.
import { writeFileSync } from "node:fs";
import { describe, it } from "vitest";
import type { FormSchema, QuestionType } from "../schema";
import { defaultApplicationSchema, emptyChecklistSchema } from "./defaults";
import type { QuestionPatch } from "./ops";
import { createBuilderStore, type BuilderStore } from "./store";

declare module "node:fs" {
  export function writeFileSync(path: URL | string, data: string): void;
}

function out(name: string, schema: FormSchema) {
  // (kept out of `new URL(..., import.meta.url)` form: Vite rewrites that pattern into an asset import)
  const here = import.meta.url;
  const target = new URL(`./__fixtures__/${name}.json`, here);
  const path = decodeURIComponent(target.pathname).replace(/^\/([A-Za-z]:)/, "$1");
  writeFileSync(path, JSON.stringify(schema, null, 2) + "\n");
}

function section(store: BuilderStore, title: string, description?: string): string {
  const r = store.getState().addSection();
  if (!r.ok) throw new Error("section");
  store.getState().updateSection(r.section.id, { title, ...(description ? { description } : {}) });
  return r.section.id;
}
function question(store: BuilderStore, sectionId: string, type: QuestionType, label: string, patch: QuestionPatch = {}): string {
  const r = store.getState().addQuestion(sectionId, type);
  if (!r.ok) throw new Error("question");
  store.getState().updateQuestion(r.question.id, { label, ...patch });
  return r.question.id;
}
function opts(store: BuilderStore, qid: string, labels: string[]) {
  const first = store.getState().schema.sections.flatMap((s) => s.items).find((q) => q.id === qid)?.options?.[0];
  if (first) store.getState().updateOption(qid, first.id, labels[0] ?? "");
  for (const l of labels.slice(1)) store.getState().addOption(qid, l);
}

describe.skipIf(!process.env["U08_WRITE_FIXTURES"])("write fixtures", () => {
  it("writes the five representative builds", () => {
    const mk = (kind: "application" | "checklist") =>
      createBuilderStore({ value: kind === "checklist" ? emptyChecklistSchema() : defaultApplicationSchema(), kind, debounceMs: 1e9 });

    out("application-default", defaultApplicationSchema());

    // 2: education, experience, choices, scale
    let s = mk("application");
    let sec = section(s, "Background", "Tell us about your studies and work.");
    question(s, sec, "education", "Education", { required: true, validation: { minRows: 1 } });
    question(s, sec, "experience", "Work experience", { validation: { minRows: 0 } });
    const notice = question(s, sec, "multiple_choice", "Notice period", { required: true, allowOther: true });
    opts(s, notice, ["Immediate", "15 days", "30 days", "60 days or more"]);
    const sec2 = section(s, "About you");
    const skills = question(s, sec2, "checkboxes", "Which tools do you use?", { validation: { minSelected: 1, maxSelected: 3 } });
    opts(s, skills, ["Tally", "Excel", "SAP", "Zoho Books"]);
    question(s, sec2, "linear_scale", "Rate your Excel skills", { validation: { scaleMax: 10, minLabel: "Beginner", maxLabel: "Expert" } });
    question(s, sec2, "paragraph", "Why do you want to join us?", { help: "A few lines are enough." });
    out("application-background", s.getState().schema);

    // 3: logic + knockout
    s = mk("application");
    sec = section(s, "Eligibility");
    const auth = question(s, sec, "multiple_choice", "Are you a Chartered Accountant?", { required: true });
    opts(s, auth, ["Yes", "No", "Pursuing"]);
    const years = question(s, sec, "number", "Years of post-qualification experience", { validation: { min: 0, max: 40, decimals: 1 } });
    s.getState().updateQuestion(years, { knockout: { op: "lt", value: 2, label: "Under 2 years" } });
    const cond = question(s, sec, "short_text", "Membership number", { validation: { pattern: "^[0-9]{6}$", patternMessage: "Six digits" } });
    const yesId = s.getState().schema.sections[1]?.items.find((q) => q.id === auth)?.options?.[0]?.id ?? "";
    s.getState().updateQuestion(cond, { conditions: { all: [{ questionId: auth, op: "equals", value: yesId }] } });
    const sec3 = section(s, "Articleship");
    s.getState().updateSection(sec3, { conditions: { all: [{ questionId: auth, op: "in", value: [s.getState().schema.sections[1]?.items.find((q) => q.id === auth)?.options?.[2]?.id ?? ""] }, { questionId: years, op: "lte", value: 1 }] } });
    question(s, sec3, "date", "Articleship start date", { validation: { minDate: "2015-01-01", maxDate: "2026-12-31" } });
    out("application-logic-knockout", s.getState().schema);

    // 4: compensation, files, link, yes/no
    s = mk("application");
    sec = section(s, "Documents and pay");
    question(s, sec, "compensation", "Expected annual CTC", { required: true });
    question(s, sec, "file", "Certificates", { validation: { accept: ["pdf", "jpg", "png"], maxSizeMb: 8, maxFiles: 3 } });
    question(s, sec, "link", "LinkedIn profile", { validation: { domainHint: "linkedin.com" } });
    question(s, sec, "yes_no", "Willing to relocate?");
    out("application-pay-and-files", s.getState().schema);

    // 5: checklist
    s = mk("checklist");
    sec = section(s, "Educational certificates", "Upload clear scans.");
    question(s, sec, "file", "Class 12 marksheet", { required: true, validation: { accept: ["pdf", "jpg"], maxSizeMb: 5, maxFiles: 1 } });
    question(s, sec, "file", "Semester marksheets", { required: true, validation: { accept: ["pdf"], maxSizeMb: 10, maxFiles: 4 } });
    const prev = section(s, "Previous employment");
    question(s, prev, "file", "Relieving letter", { validation: { accept: ["pdf", "docx"], maxSizeMb: 5, maxFiles: 1 } });
    question(s, prev, "date", "Date of relieving", { required: true });
    question(s, prev, "short_text", "Employee ID at last company");
    question(s, prev, "yes_no", "Is the PF account transferable?");
    out("checklist-documents", s.getState().schema);
  });
});
