import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { axeViolations } from "@/shared/hooks/testing";
import { server } from "@/test/msw";
import { DocumentViewer } from "./DocumentViewer";
import { companyDocumentSource, type ViewerSource } from "./sources";

// pdf.js needs a real browser (canvas, workers); here the engine is replaced by a 3-page fake and the
// viewer's own behaviour is tested. The real library is exercised by `vite build` (worker bundling) and e2e.
const destroy = vi.fn();
vi.mock("./pdfEngine", () => ({
  openPdf: vi.fn(async () => ({
    numPages: 3,
    pageSize: async () => ({ width: 600, height: 800 }),
    render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
    destroy,
  })),
}));

const pdfSource: ViewerSource = {
  load: async () => ({
    data: new ArrayBuffer(8),
    contentType: "application/pdf",
    filename: "cv.pdf",
  }),
};

beforeEach(() => {
  destroy.mockClear();
  URL.createObjectURL = vi.fn(() => "blob:img");
  URL.revokeObjectURL = vi.fn();
});

describe("DocumentViewer", () => {
  it("loads a PDF and shows page 1 / N, then pages with the buttons and arrow keys", async () => {
    render(<DocumentViewer source={pdfSource} title="Resume - Ravi" />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading document");
    const readout = await screen.findByLabelText("Current page");
    expect(readout).toHaveTextContent("1 / 3");
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(readout).toHaveTextContent("2 / 3");
    screen.getByRole("region", { name: /Resume - Ravi, page 2 of 3/ }).focus();
    await user.keyboard("{ArrowRight}");
    expect(readout).toHaveTextContent("3 / 3");
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    await user.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(readout).toHaveTextContent("1 / 3");
    expect(screen.getByRole("img", { name: "Page 1 of 3" })).toBeInTheDocument();
  });

  it("zooms with buttons and + / - keys and returns to fit width", async () => {
    render(<DocumentViewer source={pdfSource} title="Resume" />);
    const zoom = await screen.findByLabelText("Zoom level");
    const user = userEvent.setup();
    expect(zoom).toHaveTextContent("100%");
    expect(screen.getByRole("button", { name: "Fit width" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(zoom).toHaveTextContent("125%");
    expect(screen.getByRole("button", { name: "Fit width" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    screen.getByRole("region", { name: /Resume, page 1/ }).focus();
    await user.keyboard("+");
    expect(zoom).toHaveTextContent("150%");
    await user.keyboard("--");
    expect(zoom).toHaveTextContent("100%");
    await user.click(screen.getByRole("button", { name: "Fit width" }));
    expect(screen.getByRole("button", { name: "Fit width" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("toggles thumbnails and jumps to a page", async () => {
    render(<DocumentViewer source={pdfSource} title="Resume" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Show page thumbnails" }));
    const thumbs = screen.getByRole("list", { name: "Page thumbnails" });
    expect(within(thumbs).getAllByRole("button")).toHaveLength(3);
    await user.click(within(thumbs).getByRole("button", { name: "Go to page 3" }));
    expect(screen.getByLabelText("Current page")).toHaveTextContent("3 / 3");
    expect(within(thumbs).getByRole("button", { name: "Go to page 3" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("calls onPrint and download, and hides them when not allowed", async () => {
    const onPrint = vi.fn();
    const download = vi.fn(async () => {});
    const { unmount } = render(
      <DocumentViewer
        source={pdfSource}
        title="Resume"
        allowPrint
        onPrint={onPrint}
        download={download}
      />,
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Print" }));
    expect(onPrint).toHaveBeenCalledOnce();
    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(download).toHaveBeenCalledOnce();
    unmount();

    render(<DocumentViewer source={pdfSource} title="Resume" allowDownload={false} />);
    await screen.findByLabelText("Current page");
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Print" })).toBeNull();
  });

  it("never offers Download or Print without the server callbacks (no client-side fallbacks)", async () => {
    const iframe = vi.spyOn(document, "createElement");
    render(<DocumentViewer source={pdfSource} title="Resume" allowPrint />);
    await screen.findByLabelText("Current page");
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Print" })).toBeNull();
    expect(iframe.mock.calls.some(([tag]) => tag === "iframe")).toBe(false);
    iframe.mockRestore();
  });

  it("shows JPG and PNG inline", async () => {
    const source: ViewerSource = {
      load: async () => ({
        data: new ArrayBuffer(4),
        contentType: "image/png",
        filename: "id-card.png",
      }),
    };
    render(<DocumentViewer source={source} title="ID card" />);
    const img = await screen.findByRole("img", { name: "ID card" });
    expect(img).toHaveAttribute("src", "blob:img");
    expect(screen.queryByLabelText("Current page")).toBeNull();
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
  });

  it("treats DOCX and XLSX as download-only", async () => {
    const download = vi.fn(async () => {});
    const source: ViewerSource = {
      load: async () => ({
        data: new ArrayBuffer(4),
        contentType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename: "offer.docx",
      }),
    };
    render(<DocumentViewer source={source} title="Offer" download={download} allowPrint />);
    expect(await screen.findByText("This file type cannot be previewed.")).toBeInTheDocument();
    expect(screen.getByText(/offer\.docx is download-only/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zoom in" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Print" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(download).toHaveBeenCalled();
  });

  it("shows an error with Try again", async () => {
    let fail = true;
    const source: ViewerSource = {
      load: async () => {
        if (fail) throw new Error("403");
        return { data: new ArrayBuffer(4), contentType: "application/pdf", filename: "a.pdf" };
      },
    };
    render(<DocumentViewer source={source} title="Resume" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be opened");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText("Current page")).toHaveTextContent("1 / 3");
  });

  it("releases the PDF when it unmounts", async () => {
    const { unmount } = render(<DocumentViewer source={pdfSource} title="Resume" />);
    await screen.findByLabelText("Current page");
    unmount();
    expect(destroy).toHaveBeenCalled();
  });

  it("toolbar and page have no axe violations", async () => {
    const { container } = render(
      <DocumentViewer source={pdfSource} title="Resume" allowPrint onPrint={() => {}} />,
    );
    await screen.findByLabelText("Current page");
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe("companyDocumentSource", () => {
  it("reads GET /c/<co>/documents/<id>/view as bytes with type and file name", async () => {
    server.use(
      http.get(
        "*/api/v1/c/vdtc/documents/d-1/view",
        () =>
          new HttpResponse(new Uint8Array([37, 80, 68, 70]), {
            headers: {
              "Content-Type": "application/pdf",
              "Content-Disposition": "inline; filename*=UTF-8''Ravi%20CV.pdf",
            },
          }),
      ),
    );
    const out = await companyDocumentSource("vdtc", "d-1").load();
    expect(out.contentType).toBe("application/pdf");
    expect(out.filename).toBe("Ravi CV.pdf");
    expect(out.data.byteLength).toBe(4);
    await waitFor(() => expect(true).toBe(true));
  });

  it("encodes the document id in the path", async () => {
    let seen = "";
    server.use(
      http.get("*/api/v1/c/vdtc/documents/:id/view", ({ request }) => {
        seen = new URL(request.url).pathname;
        return new HttpResponse(new Uint8Array([1]), {
          headers: { "Content-Type": "application/pdf" },
        });
      }),
      http.get("*/api/v1/c/vdtc/documents/*", ({ request }) => {
        seen = new URL(request.url).pathname;
        return new HttpResponse(new Uint8Array([1]), {
          headers: { "Content-Type": "application/pdf" },
        });
      }),
    );
    await companyDocumentSource("vdtc", "a/b?c").load();
    expect(seen).toBe("/api/v1/c/vdtc/documents/a%2Fb%3Fc/view");
  });
});
