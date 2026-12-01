import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { ImportSchema } from "@/api/hooks/imports";
import { renderWithProviders } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { ImportDialog } from "./ImportDialog";

const writeSheet = vi.fn();
vi.mock("@/shared/utils/sheet", async (orig) => ({
  ...(await orig<typeof import("@/shared/utils/sheet")>()),
  writeSheet: (...a: unknown[]) => writeSheet(...a),
}));

const schema: ImportSchema = {
  entity: "departments",
  maxRows: 5000,
  columns: [
    { key: "name", header: "Name", type: "text", required: true, help: "", example: "Audit" },
    { key: "code", header: "Code", type: "text", required: true, help: "", example: "AUD" },
    {
      key: "since",
      header: "Since",
      type: "date",
      required: false,
      help: "DD-MM-YYYY",
      example: "01-04-2024",
    },
  ],
};

interface Seen {
  validate: Array<{ filename: string; checksum: string; rows: Array<Record<string, string>> }>;
  commit: Array<{ batchId: string; rowIndexes: number[] }>;
  commitKeys: Array<string | null>;
}

function mockServer(opts: {
  headers: string[];
  rows: Array<Record<string, string>>;
  validated?: Array<{
    index: number;
    status: "valid" | "invalid" | "duplicate";
    errors?: Record<string, string[]>;
  }>;
  committed?: { created: number; skippedDuplicate: number; failed: number };
}): Seen {
  const seen: Seen = { validate: [], commit: [], commitKeys: [] };
  server.use(
    http.get("*/api/v1/c/vdtc/imports/departments/schema", () => HttpResponse.json(schema)),
    http.post("*/api/v1/c/vdtc/imports/departments/parse", () =>
      HttpResponse.json({ headers: opts.headers, rows: opts.rows }),
    ),
    http.post("*/api/v1/c/vdtc/imports/departments/validate", async ({ request }) => {
      const body = (await request.json()) as Seen["validate"][number];
      seen.validate.push(body);
      const rows =
        opts.validated ?? body.rows.map((_, index) => ({ index, status: "valid" as const }));
      return HttpResponse.json({
        batchId: "b-1",
        rows: rows.map((r) => ({ errors: {}, ...r })),
      });
    }),
    http.post("*/api/v1/c/vdtc/imports/departments/commit", async ({ request }) => {
      seen.commit.push((await request.json()) as Seen["commit"][number]);
      seen.commitKeys.push(request.headers.get("Idempotency-Key"));
      const c = opts.committed ?? {
        created: seen.commit[0]?.rowIndexes.length ?? 0,
        skippedDuplicate: 0,
        failed: 0,
      };
      return HttpResponse.json({ ...c, rows: [] });
    }),
  );
  return seen;
}

function csv(name = "departments.csv", type = "text/csv", size?: number): File {
  const f = new File(["Name,Code\nAudit,AUD\n"], name, { type });
  if (size) Object.defineProperty(f, "size", { value: size });
  return f;
}

function open(onCommitted?: (r: unknown) => void) {
  return renderWithProviders(
    <ImportDialog
      open
      onClose={() => {}}
      entity="departments"
      scope="company"
      title="Import departments"
      {...(onCommitted ? { onCommitted } : {})}
    />,
  );
}

async function upload(file: File) {
  const input = await screen.findByTestId("import-file");
  await waitFor(() => expect(screen.getByRole("button", { name: "Choose file" })).toBeEnabled());
  fireEvent.change(input, { target: { files: [file] } });
}

beforeEach(() => {
  writeSheet.mockClear();
});

describe("ImportDialog", () => {
  it("step 1 has no axe violations and shows the five steps", async () => {
    mockServer({ headers: [], rows: [] });
    open();
    const dialog = await screen.findByRole("dialog", { name: "Import departments" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Choose file" })).toBeEnabled());
    const steps = within(dialog).getByRole("list", { name: "Import progress" });
    expect(within(steps).getAllByRole("listitem")).toHaveLength(5);
    expect(
      within(steps)
        .getByText(/1\. Upload/)
        .closest("li"),
    ).toHaveAttribute("aria-current", "step");
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("skips column mapping when the headers match and sends keyed rows to validate", async () => {
    const seen = mockServer({
      headers: ["name", "CODE"],
      rows: [
        { name: "Audit", CODE: "AUD" },
        { name: "Tax", CODE: "TAX" },
      ],
    });
    open();
    await upload(csv());
    expect(
      await screen.findByRole("heading", { name: "Review before importing" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Match your columns" })).toBeNull();
    expect(seen.validate[0]?.rows).toEqual([
      { name: "Audit", code: "AUD", since: "" },
      { name: "Tax", code: "TAX", since: "" },
    ]);
    expect(seen.validate[0]?.filename).toBe("departments.csv");
    expect(seen.validate[0]?.checksum).toBeTruthy();
  });

  it("asks for a manual mapping of unmatched columns and blocks until required ones are set", async () => {
    const seen = mockServer({
      headers: ["Dept", "Short"],
      rows: [{ Dept: "Audit", Short: "AUD" }],
    });
    open();
    await upload(csv());
    expect(await screen.findByRole("heading", { name: "Match your columns" })).toBeInTheDocument();
    const next = screen.getByRole("button", { name: "Check rows" });
    expect(next).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Still needed: Name, Code");
    const user = userEvent.setup();
    await user.selectOptions(screen.getByRole("combobox", { name: /Name/ }), "Dept");
    await user.selectOptions(screen.getByRole("combobox", { name: /Code/ }), "Short");
    expect(next).toBeEnabled();
    await user.click(next);
    expect(
      await screen.findByRole("heading", { name: "Review before importing" }),
    ).toBeInTheDocument();
    expect(seen.validate[0]?.rows).toEqual([{ name: "Audit", code: "AUD", since: "" }]);
  });

  it("flags invalid rows (client and server), excludes them from commit and offers an error report", async () => {
    const seen = mockServer({
      headers: ["Name", "Code", "Since"],
      rows: [
        { Name: "Audit", Code: "AUD", Since: "01-04-2024" },
        { Name: "Tax", Code: "", Since: "" },
        { Name: "Legal", Code: "LEG", Since: "31-02-2026" },
        { Name: "Old", Code: "OLD", Since: "" },
        { Name: "Dup", Code: "DUP", Since: "" },
      ],
      validated: [
        { index: 0, status: "valid" },
        { index: 1, status: "valid" },
        { index: 2, status: "valid" },
        { index: 3, status: "invalid", errors: { code: ["Code OLD is reserved."] } },
        { index: 4, status: "duplicate" },
      ],
    });
    const done = vi.fn();
    open(done);
    await upload(csv());
    await screen.findByRole("heading", { name: "Review before importing" });
    expect(
      screen.getByText(/1 valid, 1 already exist \(skipped\), 3 with errors\. 1 will be imported/),
    ).toBeInTheDocument();
    expect(screen.getByText("Code is required.")).toBeInTheDocument();
    expect(screen.getByText("Since must be a real date as DD-MM-YYYY.")).toBeInTheDocument();
    expect(screen.getByText("Code OLD is reserved.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Import row 3" })).toBeDisabled();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Download error report" }));
    expect(writeSheet).toHaveBeenCalledTimes(1);
    const [rows, columns] = writeSheet.mock.calls[0] as [
      Array<Record<string, string>>,
      Array<{ key: string }>,
      string,
    ];
    expect(columns.map((c) => c.key)).toEqual(["Name", "Code", "Since", "_errors"]);
    expect(rows.map((r) => r.Name)).toEqual(["Tax", "Legal", "Old", "Dup"]);
    expect(rows[0]?._errors).toContain("Code is required.");
    expect(rows[3]?._errors).toContain("Duplicate");

    await user.click(screen.getByRole("button", { name: "Import 1 valid row" }));
    expect(
      await screen.findByRole("heading", { name: "1 created, 0 skipped as duplicates, 0 failed" }),
    ).toBeInTheDocument();
    expect(seen.commit[0]).toEqual({ batchId: "b-1", rowIndexes: [0] });
    expect(seen.commitKeys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(done).toHaveBeenCalledWith(expect.objectContaining({ created: 1 }));
  });

  it("lets the user untick a valid row before importing", async () => {
    const seen = mockServer({
      headers: ["Name", "Code"],
      rows: [
        { Name: "A", Code: "A1" },
        { Name: "B", Code: "B1" },
      ],
    });
    open();
    await upload(csv());
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Import row 2" }));
    await user.click(screen.getByRole("button", { name: "Import 1 valid row" }));
    await screen.findByRole("heading", { name: /created/ });
    expect(seen.commit[0]?.rowIndexes).toEqual([1]);
  });

  it("reuses the commit idempotency key on retry, and uses a new one when the ticked rows change", async () => {
    const seen = mockServer({
      headers: ["Name", "Code"],
      rows: [
        { Name: "A", Code: "A1" },
        { Name: "B", Code: "B1" },
      ],
    });
    const keys: Array<string | null> = [];
    server.use(
      http.post("*/api/v1/c/vdtc/imports/departments/commit", ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        if (keys.length === 1)
          return HttpResponse.json({ code: "INTERNAL_ERROR", title: "x" }, { status: 500 });
        return HttpResponse.json({ created: 1, skippedDuplicate: 0, failed: 0, rows: [] });
      }),
    );
    open();
    await upload(csv());
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Import 2 valid rows" }));
    await waitFor(() => expect(keys).toHaveLength(1));
    await user.click(await screen.findByRole("button", { name: "Import 2 valid rows" }));
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[1]).toBe(keys[0]);
    expect(seen.commit).toHaveLength(0);
  });

  it("uses a new commit key after the ticked rows change", async () => {
    mockServer({
      headers: ["Name", "Code"],
      rows: [
        { Name: "A", Code: "A1" },
        { Name: "B", Code: "B1" },
      ],
    });
    const keys: Array<string | null> = [];
    server.use(
      http.post("*/api/v1/c/vdtc/imports/departments/commit", ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        return HttpResponse.json({ code: "INTERNAL_ERROR", title: "x" }, { status: 500 });
      }),
    );
    open();
    await upload(csv());
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Import 2 valid rows" }));
    await waitFor(() => expect(keys).toHaveLength(1));
    await user.click(await screen.findByRole("checkbox", { name: "Import row 3" }));
    await user.click(screen.getByRole("button", { name: "Import 1 valid row" }));
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[1]).not.toBe(keys[0]);
  });

  it("reports duplicates when the same file is committed again", async () => {
    mockServer({
      headers: ["Name", "Code"],
      rows: [{ Name: "A", Code: "A1" }],
      committed: { created: 0, skippedDuplicate: 1, failed: 0 },
    });
    open();
    await upload(csv());
    await userEvent.click(await screen.findByRole("button", { name: "Import 1 valid row" }));
    expect(
      await screen.findByRole("heading", { name: "0 created, 1 skipped as duplicates, 0 failed" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Every row already exists, so nothing new was created."),
    ).toBeInTheDocument();
  });

  it("rejects the wrong file type and oversize files before sending anything", async () => {
    const seen = mockServer({ headers: [], rows: [] });
    open();
    await upload(csv("notes.txt", "text/plain"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Choose an Excel (.xlsx, .xls) or CSV (.csv) file.",
    );
    fireEvent.change(screen.getByTestId("import-file"), {
      target: { files: [csv("big.csv", "text/csv", 6 * 1024 * 1024)] },
    });
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("larger than 5 MB"));
    expect(seen.validate).toHaveLength(0);
  });

  it("downloads the template from the server", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/imports/departments/schema", () => HttpResponse.json(schema)),
      http.get(
        "*/api/v1/c/vdtc/imports/departments/template",
        () =>
          new HttpResponse("x", {
            headers: { "Content-Disposition": 'attachment; filename="departments_template.xlsx"' },
          }),
      ),
    );
    const names: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      names.push(this.download);
    });
    URL.createObjectURL = vi.fn(() => "blob:t");
    URL.revokeObjectURL = vi.fn();
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Download template" }));
    await waitFor(() => expect(names).toEqual(["departments_template.xlsx"]));
    click.mockRestore();
  });
});
