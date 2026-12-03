import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { TestSet } from "@/api/hooks/assessments";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import TestSetSection from "./TestSetSection";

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
const URL_BASE = "*/api/v1/c/vdtc/jobs/j1/assessment";

const file = (over: Record<string, unknown> = {}) => ({
  id: "f1",
  label: "Set A",
  kind: "paper" as const,
  documentId: "doc-a",
  fileName: "set-a.pdf",
  sizeBytes: 20480,
  uploadedAt: "2026-12-01T09:00:00Z",
  ...over,
});

function testSet(over: Partial<TestSet> = {}): TestSet {
  return {
    exists: true,
    id: "a1",
    jobId: "j1",
    versionNo: 1,
    maxMarks: 50,
    passMarks: 20,
    instructions: "Answer all questions.",
    scored: false,
    papers: [file()],
    updatedAt: "2026-12-01T09:00:00Z",
    versions: [],
    canManage: true,
    canViewAnswerKey: false,
    ...over,
  };
}

function mockGet(data: TestSet) {
  server.use(http.get(URL_BASE, () => HttpResponse.json(data)));
}

function setup(props: Partial<JobBuilderSectionProps> = {}, permissions = ["assessments.view"]) {
  const me = makeMe({ companies: [makeCompany({ permissions })] });
  const onDirtyChange = vi.fn();
  const view = renderWithProviders(
    <TestSetSection
      company="vdtc"
      jobId="j1"
      job={{} as never}
      readOnly={false}
      onDirtyChange={onDirtyChange}
      {...props}
    />,
    { me, route: "/c/vdtc/jobs/j1/build", path: "/c/:company/jobs/:id/build" },
  );
  return { ...view, onDirtyChange };
}

describe("TestSetSection", () => {
  it("is labelled team only and shows marks, instructions and papers", async () => {
    mockGet(testSet());
    setup();
    expect(
      await screen.findByText("Team only — never shown to candidates", {}, WAIT),
    ).toBeVisible();
    expect(screen.getByLabelText(/Maximum marks/)).toHaveValue("50");
    expect(screen.getByLabelText("Pass mark")).toHaveValue("20");
    expect(screen.getByLabelText("Instructions for the team")).toHaveValue("Answer all questions.");
    const papers = screen.getByRole("list", { name: "Papers" });
    expect(within(papers).getByText("Set A")).toBeVisible();
    expect(screen.getByText(/Version 1 · maximum 50\.0 · pass mark 20\.0/)).toBeVisible();
  });

  it("hides every answer key control when the viewer cannot see the key", async () => {
    mockGet(testSet({ canViewAnswerKey: false }));
    setup();
    await screen.findByText("Team only — never shown to candidates", {}, WAIT);
    expect(screen.queryByRole("heading", { name: "Answer key" })).toBeNull();
    expect(screen.queryByText(/answer key/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /answer key/i })).toBeNull();
    expect(screen.queryByLabelText(/Answer key/i)).toBeNull();
  });

  it("shows the answer key to someone who may see it", async () => {
    mockGet(
      testSet({
        canViewAnswerKey: true,
        answerKey: file({
          id: "k1",
          label: "Answer key",
          fileName: "key.pdf",
          documentId: "doc-k",
        }),
      }),
    );
    setup({}, ["assessments.view", "assessments.answer_key.view"]);
    expect(await screen.findByRole("heading", { name: "Answer key" }, WAIT)).toBeVisible();
    expect(
      within(screen.getByRole("list", { name: "Answer key" })).getByText(/key\.pdf/),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Replace answer key" })).toBeVisible();
  });

  it("refuses more than one decimal in the marks and sends nothing", async () => {
    mockGet(testSet());
    let puts = 0;
    server.use(http.put(URL_BASE, () => (puts++, HttpResponse.json(testSet()))));
    setup();
    const user = userEvent.setup();
    const max = await screen.findByLabelText(/Maximum marks/, {}, WAIT);
    await user.clear(max);
    await user.type(max, "12.55");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/at most one decimal place/, {}, WAIT)).toBeVisible();
    await user.clear(max);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Enter the maximum marks", {}, WAIT)).toBeVisible();
    expect(puts).toBe(0);
  });

  it("rejects a pass mark above the maximum", async () => {
    mockGet(testSet());
    setup();
    const user = userEvent.setup();
    const pass = await screen.findByLabelText("Pass mark", {}, WAIT);
    await user.clear(pass);
    await user.type(pass, "60");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/cannot be more than the maximum/, {}, WAIT)).toBeVisible();
  });

  it("saves the marks and instructions", async () => {
    mockGet(testSet());
    const bodies: unknown[] = [];
    server.use(
      http.put(URL_BASE, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(testSet({ maxMarks: 62.5, updatedAt: "2026-12-01T10:00:00Z" }));
      }),
    );
    const { onDirtyChange } = setup();
    const user = userEvent.setup();
    const max = await screen.findByLabelText(/Maximum marks/, {}, WAIT);
    await user.clear(max);
    await user.type(max, "62.5");
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(bodies).toHaveLength(1), WAIT);
    expect(bodies[0]).toMatchObject({
      maxMarks: 62.5,
      passMarks: 20,
      instructions: "Answer all questions.",
      expectedUpdatedAt: "2026-12-01T09:00:00Z",
    });
    await waitFor(() => expect(screen.getByLabelText(/Maximum marks/)).toHaveValue("62.5"), WAIT);
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false), WAIT);
  });

  it("asks before making the next version once marks exist", async () => {
    mockGet(testSet({ scored: true }));
    let puts = 0;
    server.use(
      http.put(
        URL_BASE,
        () => (puts++, HttpResponse.json(testSet({ versionNo: 2, versioned: true, maxMarks: 80 }))),
      ),
    );
    setup();
    expect(
      await screen.findByText(/Marks have been entered against version 1/, {}, WAIT),
    ).toBeVisible();
    const user = userEvent.setup();
    const max = screen.getByLabelText(/Maximum marks/);
    await user.clear(max);
    await user.type(max, "80");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Create version 2?" }, WAIT);
    expect(puts).toBe(0);
    await user.click(within(dialog).getByRole("button", { name: "Create version 2" }));
    await waitFor(() => expect(puts).toBe(1), WAIT);
  });

  it("uploads a labelled paper as multipart", async () => {
    mockGet(testSet({ papers: [] }));
    const seen: { label: string | null; kind: string | null; name: string | null }[] = [];
    server.use(
      http.post(`${URL_BASE}/files`, async ({ request }) => {
        // jsdom's File is not undici's, so request.formData() cannot parse it: read the raw body.
        const raw = await request.text();
        const field = (name: string) =>
          new RegExp(`name="${name}"\r\n\r\n([^\r]*)`).exec(raw)?.[1] ?? null;
        seen.push({
          label: field("label"),
          kind: field("kind"),
          name: /filename="([^"]*)"/.exec(raw)?.[1] ?? null,
        });
        return HttpResponse.json(testSet({ papers: [file({ label: "Set B" })] }), { status: 201 });
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Paper label", {}, WAIT), "Set B");
    await user.upload(
      screen.getByLabelText("Paper (PDF)"),
      new File(["%PDF-1.4"], "b.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Add paper" }));
    await waitFor(
      () => expect(seen).toEqual([{ label: "Set B", kind: "paper", name: "b.pdf" }]),
      WAIT,
    );
  });

  it("shows the server's message when an upload is refused", async () => {
    mockGet(testSet({ papers: [] }));
    server.use(
      http.post(`${URL_BASE}/files`, () =>
        problem(400, "FILE_TYPE_NOT_ALLOWED", "This file type is not allowed. Upload: pdf."),
      ),
    );
    setup();
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Paper label", {}, WAIT), "Set A");
    await user.upload(
      screen.getByLabelText("Paper (PDF)"),
      new File(["x"], "a.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Add paper" }));
    expect(await screen.findByText(/This file type is not allowed/, {}, WAIT)).toBeVisible();
  });

  it("opens a paper in the viewer and logs a print before printing", async () => {
    mockGet(testSet());
    const printed: string[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/documents/doc-a/view", () =>
        HttpResponse.arrayBuffer(new TextEncoder().encode("%PDF-1.4").buffer as ArrayBuffer, {
          headers: { "Content-Type": "application/pdf" },
        }),
      ),
      http.post("*/api/v1/c/vdtc/documents/doc-a/printed", ({ request }) => {
        printed.push(request.url);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "View Set A" }, WAIT));
    const dialog = await screen.findByRole("dialog", {}, WAIT);
    await within(dialog).findByLabelText("Current page", {}, WAIT);
    await user.click(within(dialog).getByRole("button", { name: "Print" }));
    await waitFor(() => expect(printed).toHaveLength(1), WAIT);
  });

  it("is read-only for someone who cannot manage the test set", async () => {
    mockGet(testSet({ canManage: false }));
    setup();
    await screen.findByText(/You can read the test set but not change it/, {}, WAIT);
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add paper" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
    expect(screen.getByLabelText(/Maximum marks/)).toBeDisabled();
  });

  it("is read-only when the job cannot be edited", async () => {
    mockGet(testSet());
    setup({ readOnly: true });
    await screen.findByText(/cannot be edited in its current state/, {}, WAIT);
    expect(screen.queryByRole("button", { name: "Add paper" })).toBeNull();
  });

  it("invites the first save before papers when there is no test set yet", async () => {
    mockGet(
      testSet({
        exists: false,
        id: null,
        versionNo: 0,
        maxMarks: null,
        passMarks: null,
        instructions: "",
        papers: [],
        updatedAt: null,
      }),
    );
    setup();
    expect(await screen.findByText(/Save the maximum marks first/, {}, WAIT)).toBeVisible();
    expect(screen.getByRole("button", { name: "Save test set" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add paper" })).toBeDisabled();
  });
});
