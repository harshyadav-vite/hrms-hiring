import { render, screen, within } from "@testing-library/react";
import { BulkResultDialog } from "./BulkResultDialog";
import type { BulkResult } from "./types";

const partial: BulkResult = {
  succeeded: 4,
  failed: 1,
  results: [
    { id: "a1", ok: true },
    { id: "a2", ok: false, code: "already_in_stage", detail: "Already in Offer." },
  ],
};

describe("BulkResultDialog", () => {
  it("keeps today's wording when no wording props are given", () => {
    render(
      <BulkResultDialog
        result={partial}
        actionLabel="Move"
        onClose={() => {}}
        labelFor={(id) => `Application ${id}`}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "Move: 4 succeeded, 1 failed." }),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 row was not processed/)).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Code" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download failures as CSV" })).toBeInTheDocument();
  });

  it("says '4 applications moved. 1 skipped.' and lists the skipped row with its reason", () => {
    render(
      <BulkResultDialog
        result={partial}
        actionLabel="Move"
        nounSingular="application"
        nounPlural="applications"
        pastVerb="moved"
        onClose={() => {}}
        labelFor={(id) => `Application ${id}`}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "4 applications moved. 1 skipped." }),
    ).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Skipped rows" });
    expect(within(table).getByText("Application a2")).toBeInTheDocument();
    expect(within(table).getByText("Already in Offer.")).toBeInTheDocument();
    expect(within(table).queryByText("already_in_stage")).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Code" })).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Download skipped rows as CSV" }),
    ).toBeInTheDocument();
  });

  it("uses the singular noun for one and omits 'skipped' when nothing was skipped", () => {
    render(
      <BulkResultDialog
        result={{ succeeded: 1, failed: 0, results: [{ id: "a1", ok: true }] }}
        actionLabel="Tag"
        nounSingular="application"
        nounPlural="applications"
        pastVerb="tagged"
        onClose={() => {}}
      />,
    );
    expect(screen.getByRole("heading", { name: "1 application tagged." })).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("still says a background job was queued", () => {
    render(
      <BulkResultDialog
        result={{ succeeded: 0, failed: 0, results: [], jobRunId: "j1" }}
        actionLabel="Reject"
        nounSingular="application"
        nounPlural="applications"
        pastVerb="rejected"
        onClose={() => {}}
      />,
    );
    expect(screen.getByRole("heading")).toHaveTextContent("Queued as a background job");
  });
});
