import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderHook } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { Providers } from "@/shared/hooks/testing";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { PrintLayout, PrintPage, printFooterText } from "../print";
import { HistoryTimeline, useHistory, type HistoryItem } from ".";

const items: HistoryItem[] = [
  {
    id: "e2",
    occurredAt: "2026-11-30T09:00:00Z",
    actorLabel: "Meera Shah",
    eventType: "applications.application.moved",
    summary: "Moved VDTC-AUD-2026-0042 from Screening to Shortlisted",
    changes: {
      stage: { before: "Screening", after: "Shortlisted" },
      isKnockout: { before: false, after: null },
    },
  },
  {
    id: "e1",
    occurredAt: "2026-11-28T04:01:00Z",
    actorLabel: "System",
    eventType: "applications.application.created",
    summary: "Application received",
  },
];

describe("HistoryTimeline", () => {
  it("lists plain-language items with actor and IST date and time", () => {
    render(<HistoryTimeline items={items} />);
    const list = screen.getByRole("list", { name: "History, newest first" });
    expect(list).toHaveTextContent("Moved VDTC-AUD-2026-0042 from Screening to Shortlisted");
    expect(list).toHaveTextContent("Meera Shah · 30-11-2026 02:30 PM");
    expect(list).toHaveTextContent("System · 28-11-2026 09:31 AM");
    expect(screen.getAllByRole("button")).toHaveLength(1); // only the item with changes expands
  });

  it("expands before/after changes with readable field names and values", async () => {
    const { container } = render(<HistoryTimeline items={items} />);
    const toggle = screen.getByRole("button", { name: "Show changes (2)" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Hide changes" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    const table = screen.getByRole("table");
    expect(table).toHaveTextContent("Stage");
    expect(table).toHaveTextContent("Screening");
    expect(table).toHaveTextContent("Shortlisted");
    expect(table).toHaveTextContent("Is knockout");
    expect(table).toHaveTextContent("No");
    expect(table).toHaveTextContent("—");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("says so when there is no history", () => {
    render(<HistoryTimeline items={[]} />);
    expect(screen.getByText("No history yet.")).toBeInTheDocument();
  });
});

describe("useHistory", () => {
  const wrapper = ({ children }: { children: ReactNode }) => <Providers>{children}</Providers>;
  it("reads <resource>/history under the company", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/a-1/history", () =>
        HttpResponse.json({ results: items }),
      ),
    );
    const { result } = renderHook(() => useHistory("/applications/a-1"), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(2));
  });
  it("uses an explicit history path as given", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/history/application/a-1", () =>
        HttpResponse.json({ results: [items[1]] }),
      ),
    );
    const { result } = renderHook(() => useHistory("/history/application/a-1"), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(1));
  });
});

describe("PrintLayout", () => {
  it("shows the logo, company name and the confidential footer (H15)", () => {
    const { container } = render(
      <PrintLayout
        companyName="V. D. Tiwari & Co."
        logoUrl="/logo.png"
        printedBy="Ravi Kumar"
        printedAt="2026-11-30T09:00:00Z"
      >
        <PrintPage>
          <p>Sheet one</p>
        </PrintPage>
        <PrintPage>
          <p>Sheet two</p>
        </PrintPage>
      </PrintLayout>,
    );
    expect(screen.getByText("V. D. Tiwari & Co.")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "V. D. Tiwari & Co. logo" })).toHaveAttribute(
      "src",
      "/logo.png",
    );
    expect(
      screen.getByText("Printed by Ravi Kumar on 30-11-2026 02:30 PM · Confidential"),
    ).toBeInTheDocument();
    expect(container.querySelectorAll(".print-page")).toHaveLength(2);
    expect(container.querySelector("footer.print-footer")).not.toBeNull();
    // it nests inside the app shell's <main>, so it must not add another one
    expect(container.querySelector("main")).toBeNull();
  });

  it("builds the footer text from the formatters", () => {
    expect(printFooterText("Meera Shah", "2026-12-01T18:30:00Z")).toBe(
      "Printed by Meera Shah on 02-12-2026 12:00 AM · Confidential",
    );
  });

  it("works without a logo", () => {
    render(
      <PrintLayout companyName="Vite" printedBy="A" printedAt="2026-11-30T09:00:00Z">
        x
      </PrintLayout>,
    );
    expect(screen.queryByRole("img")).toBeNull();
  });
});
