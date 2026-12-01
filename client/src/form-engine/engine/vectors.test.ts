import { describe, expect, it } from "vitest";
import type { AnswerMap, FormSchema } from "../schema";
import { defaultApplicationSchema } from "./defaults";
import { cleanAnswers, validateAnswers, visibleQuestionIds } from "./answers";
import { knockoutFlags } from "./logic";
import { buildZodSchema } from "./zod";
import { validateSchemaAs } from "./validateSchema";
import { ANSWER_CODES } from "./constants";
import { patternProblem, patternSearch } from "./pattern";
import { ANSWER_MESSAGES } from "./messages";

/**
 * Runs the shared vectors (shared/form-engine-vectors) through the TypeScript engine and the zod
 * schema. The Python engine runs the same files (server/apps/forms/tests/test_engine_vectors.py), so
 * browser and server accept and reject exactly the same answers.
 */
interface Vector {
  name: string;
  schema: FormSchema;
  answers: Record<string, unknown>;
  partial?: boolean;
  kind?: "application" | "checklist";
  expect: {
    errors?: Record<string, string[]>;
    visible?: string[];
    knockout?: string[];
    schemaErrors?: string[];
    clean?: Record<string, unknown>;
  };
}

const modules = import.meta.glob<Vector[]>("../../../../shared/form-engine-vectors/*.json", {
  eager: true,
  import: "default",
});
const byFile = new Map<string, unknown>(
  Object.entries(modules).map(([path, data]) => [path.split("/").pop() ?? path, data]),
);
const index = byFile.get("index.json") as { files: string[] };
const files = index.files;
const vectors = (name: string): Vector[] => byFile.get(name) as Vector[];

const sortValues = (r: Record<string, string[]>): Record<string, string[]> =>
  Object.fromEntries(Object.entries(r).map(([k, v]) => [k, [...v].sort()]));

describe("shared vectors: file list", () => {
  it("the directory holds exactly the files listed in index.json", () => {
    const onDisk = [...byFile.keys()].filter(
      (n) => n !== "index.json" && n !== "calling-codes.json",
    );
    expect(onDisk.sort()).toEqual([...files].sort());
  });

  it("has at least 40 cases and unique names per file", () => {
    expect(files.reduce((n, f) => n + vectors(f).length, 0)).toBeGreaterThanOrEqual(40);
    for (const f of files) {
      const names = vectors(f).map((c) => c.name);
      expect(new Set(names).size, f).toBe(names.length);
    }
  });
});

describe("schema vectors", () => {
  for (const c of vectors("schema.json")) {
    it(c.name, () => {
      const kind =
        c.kind ?? (c.schema as { kind?: "application" | "checklist" }).kind ?? "application";
      const codes = [...new Set(validateSchemaAs(c.schema, kind).map((e) => e.code))].sort();
      expect(codes).toEqual([...new Set(c.expect.schemaErrors)].sort());
    });
  }
});

for (const file of files.filter((f) => f !== "schema.json")) {
  describe(`answer vectors: ${file}`, () => {
    for (const c of vectors(file)) {
      it(c.name, () => {
        const { schema, answers, expect: want } = c;
        expect(validateSchemaAs(schema, schema.kind), "vector schemas must be valid").toEqual([]);
        const partial = Boolean(c.partial);
        const errors = validateAnswers(schema, answers, { partial });
        expect(sortValues(errors)).toEqual(sortValues(want.errors ?? {}));
        expect([...visibleQuestionIds(schema, answers)].sort()).toEqual(
          [...(want.visible ?? [])].sort(),
        );
        expect(
          knockoutFlags(schema, answers)
            .map((f) => f.questionId)
            .sort(),
        ).toEqual([...(want.knockout ?? [])].sort());
        if (want.clean) expect(cleanAnswers(schema, answers)).toEqual(want.clean);

        // the zod schema agrees with the engine: same codes at the same paths, cleaned output on success
        const parsed = buildZodSchema(schema, { partial }).safeParse(answers);
        if (Object.keys(errors).length === 0) {
          expect(parsed.success).toBe(true);
          if (parsed.success && want.clean) expect(parsed.data).toEqual(want.clean);
        } else {
          expect(parsed.success).toBe(false);
          if (!parsed.success) {
            const got: Record<string, string[]> = {};
            for (const issue of parsed.error.issues) {
              const code = (issue as unknown as { params?: { code?: string } }).params?.code ?? "";
              (got[String(issue.path[0])] ??= []).push(code);
            }
            expect(sortValues(got)).toEqual(sortValues(errors));
          }
        }
      });
    }
  });
}

describe("engine extras", () => {
  const DECL = "The information I have given is true and complete.";

  it("defaultApplicationSchema equals the first schema vector and is valid", () => {
    const built = defaultApplicationSchema(DECL);
    expect(validateSchemaAs(built, "application")).toEqual([]);
    const first = vectors("schema.json")[0];
    expect(first?.name).toBe("default application schema is valid");
    expect(built).toEqual(first?.schema);
  });

  it("every answer code has a message", () => {
    expect(Object.keys(ANSWER_MESSAGES).sort()).toEqual([...ANSWER_CODES].sort());
  });

  it("never throws on odd answers", () => {
    const schema = defaultApplicationSchema(DECL);
    for (const answers of [
      {},
      { qfullname: null },
      { qresume: "x" },
      { qphone: { a: 1 } },
      { qdeclaration: [] },
    ]) {
      validateAnswers(schema, answers as AnswerMap);
      cleanAnswers(schema, answers as AnswerMap);
      knockoutFlags(schema, answers as AnswerMap);
    }
    expect(
      Object.keys(validateAnswers(schema, "nope" as unknown as AnswerMap)).length,
    ).toBeGreaterThan(0);
  });

  it("validateSchema survives garbage", () => {
    for (const junk of [null, 5, "x", [], {}, { sections: 5 }]) {
      expect(validateSchemaAs(junk, "application").length).toBeGreaterThan(0);
    }
  });
});

describe("pattern safety", () => {
  const hostile = [
    "a".repeat(499) + "!",
    "a".repeat(250) + "b".repeat(249) + "!",
    "ab".repeat(250).slice(0, 499) + "!",
    " ".repeat(499) + "x",
  ];

  it("every pattern used by a vector runs fast on hostile input", () => {
    const patterns = new Set<string>();
    for (const f of files) {
      for (const c of vectors(f)) {
        for (const s of Array.isArray(c.schema.sections) ? c.schema.sections : []) {
          for (const q of Array.isArray(s?.items) ? s.items : []) {
            const p = q?.validation?.pattern;
            if (typeof p === "string" && !patternProblem(p)) patterns.add(p);
          }
        }
      }
    }
    expect(patterns.size).toBeGreaterThanOrEqual(10);
    for (const p of patterns) {
      for (const text of hostile) {
        const start = performance.now();
        patternSearch(p, text);
        expect(performance.now() - start, p).toBeLessThan(50);
      }
    }
  });

  it("known catastrophic patterns are refused", () => {
    for (const p of [
      "^((a+))+$",
      "^(a|a)*$",
      "^(a+)+$",
      "^(a*)*$",
      "(a|aa)+b",
      "^a*a*a*b$",
      "^(a?){30}a{30}$",
    ]) {
      expect(patternProblem(p), p).toBe(true);
    }
  });

  it("answers over 500 characters are never scanned", () => {
    expect(patternSearch("^a*$", "a".repeat(500))).toBe(true);
    expect(patternSearch("^a*$", "a".repeat(501))).toBe(false);
  });
});
