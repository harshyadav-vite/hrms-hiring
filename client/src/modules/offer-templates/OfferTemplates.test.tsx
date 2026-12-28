import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { JobOfferTemplate, OfferTemplateRow } from "@/api/hooks/offers";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import OfferTemplateSection from "./OfferTemplateSection";
import { UploadDialog } from "./components/UploadDialog";
import OfferTemplatesPage from "./pages/OfferTemplatesPage";

// pdf.js needs a real browser; the viewer's engine is replaced by a one-page fake.
vi.mock("@/shared/components/viewer/pdfEngine", () => ({
  openPdf: vi.fn(async () => ({
    numPages: 1,
    pageSize: async () => ({ width: 600, height: 800 }),
    render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
    destroy: () => {},
  })),
}));

const WAIT = { timeout: 10_000 };
const BASE = "*/api/v1/c/vdtc/offer-templates";

const row = (over: Partial<OfferTemplateRow> = {}): OfferTemplateRow => ({
  id: "t1",
  name: "Standard offer",
  version: 1,
  versionCount: 1,
  isDraftSeed: false,
  salaryCheckPassed: true,
  mergeFields: ["candidate_name", "designation"],
  documentId: "doc-t1",
  fileName: "offer.docx",
  sizeBytes: 20480,
  createdAt: "2026-12-01T09:00:00Z",
  updatedAt: "2026-12-01T09:00:00Z",
  ...over,
});

const page = (results: OfferTemplateRow[]) => ({
  results,
  nextCursor: null,
  prevCursor: null,
  count: results.length,
});

const FIELDS = [
  { name: "candidate_name", description: "The candidate's full name" },
  { name: "designation", description: "The job title offered" },
];

function mockFields() {
  server.use(http.get(`${BASE}/fields`, () => HttpResponse.json({ fields: FIELDS })));
}

function me(permissions: string[]) {
  return makeMe({ companies: [makeCompany({ permissions })] });
}

const docx = () =>
  new File(["PK"], "offer.docx", {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });

describe("UploadDialog", () => {
  function open() {
    mockFields();
    return renderWithProviders(<UploadDialog company="vdtc" open onClose={() => {}} />, {
      me: me(["offer_templates.manage"]),
      route: "/c/vdtc/settings/offer-templates",
      path: "/c/:company/settings/offer-templates",
    });
  }

  it("shows each line that mentions pay when the salary check refuses the file", async () => {
    server.use(
      http.post(BASE, () =>
        problem(400, "SALARY_WORDS_FOUND", "The letter mentions pay on 2 lines.", {
          fieldErrors: { lines: ["Your CTC is fixed.", "Allowance: none"] },
        }),
      ),
    );
    open();
    const user = userEvent.setup();
    await user.upload(await screen.findByLabelText("Word file", {}, WAIT), docx());
    await user.click(screen.getByRole("button", { name: "Upload" }));
    const list = await screen.findByRole("list", { name: "Lines that mention pay" }, WAIT);
    const items = within(list).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Your CTC is fixed.", "Allowance: none"]);
    expect(screen.getByText(/must not state pay/)).toBeVisible();
    expect(screen.getByRole("dialog")).toBeVisible(); // stays open so the file can be replaced
  });

  it("names merge fields that are not allowed", async () => {
    server.use(
      http.post(BASE, () =>
        problem(
          400,
          "UNKNOWN_MERGE_FIELD",
          "The template uses merge fields that are not allowed.",
          {
            fieldErrors: { mergeFields: ["salary", "ctc"] },
          },
        ),
      ),
    );
    open();
    const user = userEvent.setup();
    await user.upload(await screen.findByLabelText("Word file", {}, WAIT), docx());
    await user.click(screen.getByRole("button", { name: "Upload" }));
    expect(await screen.findByText("These merge fields are not allowed", {}, WAIT)).toBeVisible();
    expect(screen.getByText("salary")).toBeVisible();
    expect(screen.getByText("ctc")).toBeVisible();
  });

  it("shows why an unsafe document was refused", async () => {
    server.use(
      http.post(BASE, () =>
        problem(
          400,
          "DOCX_UNSAFE",
          "The document contains a macro or an embedded object, which is not allowed.",
        ),
      ),
    );
    open();
    const user = userEvent.setup();
    await user.upload(await screen.findByLabelText("Word file", {}, WAIT), docx());
    await user.click(screen.getByRole("button", { name: "Upload" }));
    expect(
      await screen.findByText(/contains a macro or an embedded object/, {}, WAIT),
    ).toBeVisible();
  });

  it("uploads with the name and closes on success", async () => {
    const sent: { name: string | null; file: string | null }[] = [];
    server.use(
      http.post(BASE, async ({ request }) => {
        // jsdom's File is not undici's, so request.formData() cannot parse it: read the raw body.
        const raw = await request.text();
        sent.push({
          name: /name="name"\s+(\S[^\r\n]*)/.exec(raw)?.[1] ?? null,
          file: /filename="([^"]*)"/.exec(raw)?.[1] ?? null,
        });
        return HttpResponse.json(row({ version: 2, versionCount: 2 }), { status: 201 });
      }),
    );
    const onClose = vi.fn();
    mockFields();
    renderWithProviders(<UploadDialog company="vdtc" open onClose={onClose} />, {
      me: me(["offer_templates.manage"]),
      route: "/c/vdtc/settings/offer-templates",
      path: "/c/:company/settings/offer-templates",
    });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Template name", {}, WAIT), "Standard offer");
    await user.upload(screen.getByLabelText("Word file"), docx());
    await user.click(screen.getByRole("button", { name: "Upload" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled(), WAIT);
    expect(sent).toEqual([{ name: "Standard offer", file: "offer.docx" }]);
  });

  it("lists the merge fields and has no salary field", async () => {
    open();
    await screen.findByText("Merge fields you can use", {}, WAIT);
    const text = document.body.textContent ?? "";
    expect(text).toContain("{{ candidate_name }}");
    expect(text).not.toMatch(/\{\{ (salary|ctc)/);
  });
});

describe("OfferTemplatesPage", () => {
  function list(results: OfferTemplateRow[]) {
    server.use(http.get(BASE, () => HttpResponse.json(page(results))));
  }
  function renderPage(permissions: string[]) {
    return renderWithProviders(<OfferTemplatesPage />, {
      me: me(permissions),
      route: "/c/vdtc/settings/offer-templates",
      path: "/c/:company/settings/offer-templates",
    });
  }

  beforeEach(() => window.localStorage.clear());

  it("lists templates with their status and offers upload to a manager", async () => {
    list([row(), row({ id: "t2", name: "Offer letter (DRAFT)", isDraftSeed: true })]);
    renderPage(["offer_templates.manage", "offers.view"]);
    expect(await screen.findByText("Standard offer", {}, WAIT)).toBeVisible();
    expect(screen.getByText("Offer letter (DRAFT)")).toBeVisible();
    expect(screen.getByText("Draft placeholder")).toBeVisible();
    expect(screen.getByText("Passed the checks")).toBeVisible();
    expect(screen.getByRole("button", { name: "Upload template" })).toBeVisible();
  });

  it("hides upload for someone who may only view", async () => {
    list([row()]);
    renderPage(["offers.view"]);
    await screen.findByText("Standard offer", {}, WAIT);
    expect(screen.queryByRole("button", { name: "Upload template" })).toBeNull();
  });

  it("opens a template, runs the checks again and shows the lines that fail", async () => {
    list([row()]);
    server.use(
      http.get(`${BASE}/t1`, () =>
        HttpResponse.json(
          row({
            versions: [
              {
                id: "t1",
                version: 1,
                isDraftSeed: false,
                salaryCheckPassed: true,
                createdAt: "2026-12-01T09:00:00Z",
              },
            ],
          }),
        ),
      ),
      http.post(`${BASE}/t1/check`, () =>
        HttpResponse.json({
          template: row({ salaryCheckPassed: false }),
          passed: false,
          unsafe: null,
          unknownFields: [],
          lines: ["Gross pay Rs. 5000"],
          fields: ["candidate_name"],
        }),
      ),
    );
    renderPage(["offer_templates.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByText("Standard offer", {}, WAIT));
    const dialog = await screen.findByRole("dialog", {}, WAIT);
    expect(await within(dialog).findByText("Version 1 of 1", {}, WAIT)).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: "Run the checks again" }));
    const lines = await within(dialog).findByRole("list", { name: "Lines that mention pay" }, WAIT);
    expect(within(lines).getByText("Gross pay Rs. 5000")).toBeVisible();
  });

  it("previews with sample data in the viewer dialog", async () => {
    list([row()]);
    let previews = 0;
    server.use(
      http.get(`${BASE}/t1`, () => HttpResponse.json(row({ versions: [] }))),
      http.post(`${BASE}/t1/preview`, () => {
        previews += 1;
        return HttpResponse.json(
          { templateId: "t1", documentId: "doc-p", fileName: "preview.pdf", pageCount: 1 },
          { status: 201 },
        );
      }),
      http.get("*/api/v1/c/vdtc/documents/doc-p/view", () =>
        HttpResponse.arrayBuffer(new TextEncoder().encode("%PDF-1.4").buffer as ArrayBuffer, {
          headers: { "Content-Type": "application/pdf" },
        }),
      ),
    );
    renderPage(["offer_templates.manage"]);
    const user = userEvent.setup();
    await user.click(await screen.findByText("Standard offer", {}, WAIT));
    const dialog = await screen.findByRole("dialog", {}, WAIT);
    await user.click(
      await within(dialog).findByRole("button", { name: "Preview with sample data" }, WAIT),
    );
    await waitFor(() => expect(previews).toBe(1), WAIT);
    await screen.findByRole("dialog", { name: "Preview: Standard offer" }, WAIT);
  });
});

describe("OfferTemplateSection (tab 6)", () => {
  const props = (over: Partial<JobBuilderSectionProps> = {}): JobBuilderSectionProps => ({
    company: "vdtc",
    jobId: "j1",
    job: {} as never,
    readOnly: false,
    onDirtyChange: () => {},
    ...over,
  });

  function mockJob(data: JobOfferTemplate) {
    server.use(
      http.get("*/api/v1/c/vdtc/jobs/j1/offer-template", () => HttpResponse.json(data)),
      http.get(BASE, () =>
        HttpResponse.json(
          page([row(), row({ id: "t2", name: "Offer letter (DRAFT)", isDraftSeed: true })]),
        ),
      ),
    );
  }
  function renderSection(permissions: string[], over: Partial<JobBuilderSectionProps> = {}) {
    return renderWithProviders(<OfferTemplateSection {...props(over)} />, {
      me: me(permissions),
      route: "/c/vdtc/jobs/j1/build",
      path: "/c/:company/jobs/:id/build",
    });
  }

  it("picks a template and shows which version letters will use", async () => {
    mockJob({ template: null, effective: null });
    const puts: unknown[] = [];
    server.use(
      http.put("*/api/v1/c/vdtc/jobs/j1/offer-template", async ({ request }) => {
        puts.push(await request.json());
        return HttpResponse.json({ template: row(), effective: row({ version: 2, id: "t1b" }) });
      }),
    );
    renderSection(["offer_templates.manage", "offers.view"]);
    const user = userEvent.setup();
    const select = await screen.findByLabelText("Offer letter template", {}, WAIT);
    await waitFor(
      () =>
        expect(within(select).getByRole("option", { name: /Standard offer/ })).toBeInTheDocument(),
      WAIT,
    );
    await user.selectOptions(select, "t1");
    await waitFor(() => expect(puts).toEqual([{ templateId: "t1" }]), WAIT);
    expect(await screen.findByText(/version 2/, {}, WAIT)).toBeVisible();
  });

  it("warns that the draft placeholder must be replaced", async () => {
    mockJob({
      template: row({ id: "t2", name: "Offer letter (DRAFT)", isDraftSeed: true }),
      effective: row({ id: "t2", name: "Offer letter (DRAFT)", isDraftSeed: true }),
    });
    renderSection(["offer_templates.manage", "offers.view"]);
    expect(await screen.findByText(/This is the draft placeholder/, {}, WAIT)).toBeVisible();
    expect(screen.getByRole("button", { name: "Preview with sample data" })).toBeVisible();
  });

  it("says so when the chosen template no longer passes its checks", async () => {
    mockJob({ template: row({ salaryCheckPassed: false }), effective: null });
    renderSection(["offer_templates.manage", "offers.view"]);
    expect(await screen.findByText(/no longer passes its checks/, {}, WAIT)).toBeVisible();
  });

  it("only shows the choice to someone who cannot manage templates", async () => {
    mockJob({ template: row(), effective: row() });
    renderSection(["offers.view"]);
    await screen.findAllByText("Standard offer", {}, WAIT);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Preview with sample data" })).toBeNull();
    expect(screen.queryByRole("link", { name: /Manage offer letter templates/ })).toBeNull();
  });

  it("is read-only when the job cannot be edited", async () => {
    mockJob({ template: row(), effective: row() });
    renderSection(["offer_templates.manage", "offers.view"], { readOnly: true });
    await screen.findAllByText("Standard offer", {}, WAIT);
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});
