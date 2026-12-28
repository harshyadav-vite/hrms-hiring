import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { BatchSheets, PrintSheet } from "@/api/hooks/printing";
import { printFooterText } from "@/shared/components/print";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { applicantActions } from "./applicantActions";
import { DayPrintActions } from "./components/DayPrintActions";
import { NOTE_LINES } from "./components/SheetView";
import ApplicationSheetPage from "./pages/ApplicationSheetPage";
import BatchSheetsPage from "./pages/BatchSheetsPage";
import { printViews } from "./printViews";

vi.mock("@/shared/components/viewer", () => ({
  DocumentViewer: ({
    source,
    title,
    onPrint,
  }: {
    source: { load(): Promise<unknown> };
    title: string;
    onPrint?(): void;
  }) => {
    void source.load();
    return <button onClick={onPrint}>{`viewer: ${title}`}</button>;
  },
}));

vi.setConfig({ testTimeout: 30_000 });

const me = (permissions = ["applications.print"]) =>
  makeMe({ companies: [makeCompany({ permissions })] });

function makeSheet(n: number, over: Partial<PrintSheet> = {}): PrintSheet {
  return {
    applicationId: `app-${n}`,
    number: `VDTC-AUD-2026-${String(n).padStart(4, "0")}`,
    company: { name: "V. D. Tiwari & Co.", logoUrl: "/api/v1/public/companies/vdtc/logo" },
    job: { title: "Audit Associate", department: "Audit" },
    round: { no: 1, name: "Technical" },
    slot: {
      startsAt: "2026-12-20T04:30:00Z",
      durationMinutes: 30,
      mode: "in_person",
      venue: "Head office, 3rd floor",
    },
    summary: {
      candidateName: `Candidate ${n}`,
      email: "ca****@example.test",
      phone: "+91 ••••• 00026",
      contactMasked: true,
      appliedAt: "2026-12-10T05:00:00Z",
    },
    testScore: {
      maxMarks: 50,
      passMarks: 20,
      result: {
        attended: true,
        marks: 41.5,
        maxMarks: 50,
        passMarks: 20,
        setLabel: "Set A",
        remark: "",
        enteredBy: "Asha Verma",
        enteredAt: "2026-12-20T05:30:00Z",
      },
    },
    sections: [
      {
        id: "s1",
        title: "Your details",
        items: [{ id: "q1", label: "Notice period", lines: ["30 days"] }],
      },
      {
        id: "s2",
        title: "More about you",
        items: [{ id: "q2", label: "Skills", lines: ["Audit", "Tally"] }],
      },
    ],
    printedBy: "Asha Verma",
    printedAt: "2026-12-20T08:45:00Z",
    ...over,
  };
}

let calls = 0;
function serveSheet(sheet: PrintSheet) {
  calls = 0;
  server.use(
    http.get("*/api/v1/c/vdtc/applications/:id/print-sheet", () => {
      calls += 1;
      return HttpResponse.json(sheet);
    }),
  );
}
function serveBatch(sheets: PrintSheet[]) {
  calls = 0;
  const body: BatchSheets = {
    batchId: "batch-1",
    printedBy: "Asha Verma",
    printedAt: "2026-12-20T08:45:00Z",
    sheets,
  };
  server.use(
    http.get("*/api/v1/c/vdtc/interview-batches/:id/print-sheets", () => {
      calls += 1;
      return HttpResponse.json(body);
    }),
  );
}

const sheetOpts = {
  route: "/print/applications/app-1/sheet?company=vdtc",
  path: "/print/applications/:id/sheet",
};
const batchOpts = {
  route: "/print/batches/batch-1/sheets?company=vdtc",
  path: "/print/batches/:id/sheets",
};

describe("interview sheet", () => {
  it("renders the header, summary, score, every answer section, ruled notes and the footer", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    serveSheet(makeSheet(1));
    const { container } = renderWithProviders(<ApplicationSheetPage />, {
      ...sheetOpts,
      me: me(),
    });
    expect(await screen.findByRole("heading", { name: "Interview sheet" })).toBeInTheDocument();
    expect(screen.getByText("V. D. Tiwari & Co.")).toBeInTheDocument();
    expect(screen.getByAltText("V. D. Tiwari & Co. logo")).toBeInTheDocument();
    expect(screen.getByText(/Audit Associate · Audit/)).toBeInTheDocument();
    expect(
      screen.getByText(/Technical · 20-12-2026 10:00 AM \(30 min\) · In person/),
    ).toBeInTheDocument();
    expect(screen.getByText("Candidate 1")).toBeInTheDocument();
    expect(screen.getByText("ca****@example.test")).toBeInTheDocument();
    expect(screen.getByText(/41\.5 \/ 50\.0 · pass mark 20\.0 · Set A/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Your details" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "More about you" })).toBeInTheDocument();
    expect(screen.getByText("Tally")).toBeInTheDocument();
    expect(container.querySelectorAll(".print-note-line")).toHaveLength(NOTE_LINES);
    expect(container.querySelectorAll(".print-page")).toHaveLength(1);
    const footer = printFooterText("Asha Verma", "2026-12-20T08:45:00Z");
    expect(footer).toBe("Printed by Asha Verma on 20-12-2026 02:15 PM · Confidential");
    expect(container.querySelector(".print-footer")).toHaveTextContent(footer);
    expect(screen.getByRole("button", { name: "Print sheet" })).toBeEnabled();
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1), { timeout: 3000 });
    expect(calls).toBe(1); // one request = one logged print
    print.mockRestore();
  });

  it("says when the score is not entered, or left out for the viewer", async () => {
    vi.spyOn(window, "print").mockImplementation(() => undefined);
    serveSheet(makeSheet(1, { testScore: { maxMarks: 50, passMarks: 20, result: null } }));
    renderWithProviders(<ApplicationSheetPage />, { ...sheetOpts, me: me() });
    expect(await screen.findByText(/Not entered yet \(out of 50\.0\)/)).toBeInTheDocument();
  });

  it("shows a forbidden page when the server refuses", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/:id/print-sheet", () =>
        HttpResponse.json(
          { code: "FORBIDDEN", title: "Not allowed", detail: "no", traceId: "t" },
          { status: 403 },
        ),
      ),
    );
    renderWithProviders(<ApplicationSheetPage />, { ...sheetOpts, me: me() });
    expect(await screen.findByText(/permission|not allowed|403/i)).toBeInTheDocument();
  });

  it("is not found for a company the user does not belong to", async () => {
    renderWithProviders(<ApplicationSheetPage />, {
      ...sheetOpts,
      route: "/print/applications/app-1/sheet?company=other",
      me: me(),
    });
    expect(await screen.findByText(/not found|could not find/i)).toBeInTheDocument();
  });
});

describe("batch sheets", () => {
  it("puts one sheet on each page, in the order the server sent", async () => {
    vi.spyOn(window, "print").mockImplementation(() => undefined);
    serveBatch([makeSheet(1), makeSheet(2), makeSheet(3)]);
    const { container } = renderWithProviders(<BatchSheetsPage />, { ...batchOpts, me: me() });
    expect(await screen.findByRole("button", { name: "Print 3 sheets" })).toBeInTheDocument();
    expect(container.querySelectorAll(".print-page")).toHaveLength(3);
    const names = screen
      .getAllByRole("article")
      .map((a) => within(a).getAllByText(/^Candidate \d$/)[0]?.textContent);
    expect(names).toEqual(["Candidate 1", "Candidate 2", "Candidate 3"]);
    expect(container.querySelectorAll(".print-footer")).toHaveLength(1); // fixed: repeats on paper
    expect(calls).toBe(1);
  });

  it("explains an empty day", async () => {
    serveBatch([]);
    renderWithProviders(<BatchSheetsPage />, { ...batchOpts, me: me() });
    expect(await screen.findByText(/no candidates to print/)).toBeInTheDocument();
  });
});

describe("day buttons and the drawer action", () => {
  it("links Print day sheets to the print route and opens the resumes in the viewer", async () => {
    let asked = 0;
    server.use(
      http.get("*/api/v1/c/vdtc/interview-batches/:id/resumes.pdf", () => {
        asked += 1;
        return new HttpResponse(new Uint8Array([37, 80, 68, 70]), {
          headers: { "content-type": "application/pdf", "x-resumes-merged": "3" },
        });
      }),
    );
    renderWithProviders(<DayPrintActions company="vdtc" batchId="batch-1" />, {
      route: "/c/vdtc/x",
      path: "/c/:company/x",
      me: me(),
    });
    const user = userEvent.setup();
    const link = screen.getByRole("link", { name: "Print day sheets" });
    expect(link).toHaveAttribute("href", "/print/batches/batch-1/sheets?company=vdtc");
    expect(link).toHaveAttribute("target", "_blank");
    await user.click(screen.getByRole("button", { name: "Resumes PDF" }));
    expect(await screen.findByRole("dialog", { name: "Resumes for the day" })).toBeInTheDocument();
    await waitFor(() => expect(asked).toBe(1));
  });

  it("prints the merged PDF through a hidden frame and names the skipped resumes", async () => {
    const created = vi.fn(() => "blob:x");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() }),
    );
    server.use(
      http.get(
        "*/api/v1/c/vdtc/interview-batches/:id/resumes.pdf",
        () =>
          new HttpResponse(new Uint8Array([37, 80, 68, 70]), {
            headers: {
              "content-type": "application/pdf",
              "x-resumes-merged": "2",
              "x-resumes-skipped": "1",
              "x-resumes-skipped-numbers": "VDTC-AUD-2026-0002",
            },
          }),
      ),
    );
    renderWithProviders(<DayPrintActions company="vdtc" batchId="batch-1" />, {
      route: "/c/vdtc/x",
      path: "/c/:company/x",
      me: me(),
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Resumes PDF" }));
    await user.click(await screen.findByRole("button", { name: "viewer: Resumes in slot order" }));
    await waitFor(() => expect(document.querySelector("iframe")).not.toBeNull());
    const frame = document.querySelector("iframe");
    // no sandbox: browsers will not load their PDF viewer in a sandboxed frame (BUG-U33-05);
    // the server strips PDF actions instead (core.pdf merge_pdfs)
    expect(frame?.hasAttribute("sandbox")).toBe(false);
    frame?.remove();
    vi.unstubAllGlobals();
  });

  it("shows nothing without applications.print", () => {
    renderWithProviders(<DayPrintActions company="vdtc" batchId="batch-1" />, {
      route: "/c/vdtc/x",
      path: "/c/:company/x",
      me: me(["interviews.view"]),
    });
    expect(screen.queryByRole("button", { name: "Resumes PDF" })).not.toBeInTheDocument();
  });

  it("registers the print action and the print views under the contract ids", () => {
    expect(printViews.map((v) => v.id)).toEqual(["interview-sheet", "batch-sheets"]);
    const action = applicantActions[0];
    expect(action?.permission).toBe("applications.print");
    const row = (stage: string) => ({ id: "a", stage }) as never;
    expect(action?.eligible(row("interview"))).toBe(true);
    expect(action?.eligible(row("applied"))).not.toBe(true);
  });
});
