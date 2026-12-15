import type { ImportColumn, ImportSchema } from "@/api/hooks/imports";
import {
  applyMapping,
  autoMap,
  buildPreview,
  checkCell,
  mappingIsComplete,
  numberInTextColumnErrors,
  unmappedHeaders,
  validateRows,
} from "./importModel";

const col = (over: Partial<ImportColumn>): ImportColumn => ({
  key: "k",
  header: "K",
  type: "text",
  required: false,
  help: "",
  example: "",
  ...over,
});

describe("autoMap", () => {
  const columns = [
    col({ key: "fullName", header: "Full name", required: true }),
    col({ key: "email", header: "Email", type: "email", required: true }),
  ];
  it("matches by header or key, ignoring case and punctuation", () => {
    expect(autoMap(columns, ["FULL_NAME", "e-mail"])).toEqual({
      fullName: "FULL_NAME",
      email: "e-mail",
    });
    expect(autoMap(columns, ["fullName", "Email "])).toEqual({
      fullName: "fullName",
      email: "Email ",
    });
  });
  it("reports spare headers and completeness", () => {
    const m = autoMap(columns, ["Full name", "Email", "Notes"]);
    expect(unmappedHeaders(["Full name", "Email", "Notes"], m)).toEqual(["Notes"]);
    expect(mappingIsComplete(columns, ["Full name", "Email", "Notes"], m)).toBe(false);
    expect(
      mappingIsComplete(columns, ["Full name", "Email"], autoMap(columns, ["Full name", "Email"])),
    ).toBe(true);
  });
});

describe("checkCell", () => {
  it("checks required, email, phone, date, number, boolean and enum", () => {
    expect(checkCell(col({ header: "Name", required: true }), " ").error).toBe("Name is required.");
    expect(checkCell(col({ type: "email", header: "Email" }), "a@b").error).toMatch(/valid email/);
    expect(checkCell(col({ type: "email", header: "Email" }), "a@b.in").error).toBeUndefined();
    expect(
      checkCell(col({ type: "phone", header: "Phone" }), "+91 98765 43210").error,
    ).toBeUndefined();
    expect(checkCell(col({ type: "phone", header: "Phone" }), "12ab").error).toMatch(
      /phone number/,
    );
    expect(checkCell(col({ type: "date", header: "DOJ" }), "30-11-2026").error).toBeUndefined();
    expect(checkCell(col({ type: "date", header: "DOJ" }), "2026-11-30").error).toMatch(
      /DD-MM-YYYY/,
    );
    expect(checkCell(col({ type: "date", header: "DOJ" }), "31-02-2026").error).toMatch(
      /real date/,
    );
    expect(checkCell(col({ type: "number", header: "Openings" }), "1,200").error).toBeUndefined();
    expect(checkCell(col({ type: "number", header: "Openings" }), "x").error).toMatch(/number/);
    expect(checkCell(col({ type: "boolean", header: "Remote" }), "yes")).toEqual({ value: "Yes" });
    expect(checkCell(col({ type: "boolean", header: "Remote" }), "maybe").error).toMatch(
      /Yes or No/,
    );
  });
  it("normalises enum values to the allowed spelling", () => {
    const c = col({
      type: "enum",
      header: "Type",
      choices: ["Full-time", { value: "Contract", label: "Contract" }],
    });
    expect(checkCell(c, "full-TIME")).toEqual({ value: "Full-time" });
    expect(checkCell(c, "Casual").error).toBe("Type must be one of: Full-time, Contract.");
  });
});

describe("validateRows", () => {
  it("returns normalised rows and per-row errors by column key", () => {
    const schema: ImportSchema = {
      entity: "x",
      maxRows: 10,
      columns: [
        col({ key: "name", header: "Name", required: true }),
        col({ key: "remote", header: "Remote", type: "boolean" }),
      ],
    };
    const out = validateRows(schema, [
      { name: "A", remote: "y" },
      { name: "", remote: "" },
    ]);
    expect(out.rows[0]).toEqual({ name: "A", remote: "Yes" });
    expect(out.errors[0]).toEqual({});
    expect(out.errors[1]).toEqual({ name: ["Name is required."] });
  });
});

describe("buildPreview", () => {
  it("keeps the server's warnings on a row that stays valid, and none otherwise", () => {
    const rows = [{ a: "x" }, { a: "y" }];
    const preview = buildPreview(
      rows,
      [{}, {}],
      [
        {
          index: 0,
          status: "valid",
          errors: {},
          warnings: { a: ["Ignored: only a rehire uses this."] },
        },
        { index: 1, status: "valid", errors: {} },
      ],
    );
    expect(preview[0]?.status).toBe("valid");
    expect(preview[0]?.warnings).toEqual({ a: ["Ignored: only a rehire uses this."] });
    expect(preview[1]?.warnings).toEqual({});
  });
});

describe("numeric sheet cells", () => {
  const columns = [
    col({ key: "openings", header: "Openings", type: "number" }),
    col({ key: "empId", header: "Employee ID", asText: true }),
  ];
  const rows = [
    { Count: 3, "Emp No": 412 },
    { Count: "4", "Emp No": "0412" },
  ];
  const mapping = { openings: "Count", empId: "Emp No" };

  it("turns a number cell into text instead of throwing", () => {
    expect(applyMapping(columns, mapping, rows)).toEqual([
      { openings: "3", empId: "412" },
      { openings: "4", empId: "0412" },
    ]);
  });

  it("refuses a number mapped by hand onto a text-only column, and only that", () => {
    expect(numberInTextColumnErrors(columns, mapping, rows)).toEqual([
      { empId: ["Format the Employee ID column as text."] },
      {},
    ]);
    const schema: ImportSchema = { entity: "x", columns, maxRows: 100 };
    const check = validateRows(
      schema,
      applyMapping(columns, mapping, rows),
      numberInTextColumnErrors(columns, mapping, rows),
    );
    expect(check.errors[0]).toEqual({ empId: ["Format the Employee ID column as text."] });
    expect(check.errors[1]).toEqual({});
  });
});
