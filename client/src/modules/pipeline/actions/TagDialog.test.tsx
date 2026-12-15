import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { makeRow } from "../testData";
import { TagDialog } from "./TagDialog";

vi.setConfig({ testTimeout: 30_000 });

function setup() {
  const me = makeMe({ companies: [makeCompany({ permissions: ["applications.tags"] })] });
  server.use(
    http.get("*/api/v1/c/vdtc/tags", () =>
      HttpResponse.json({
        results: [{ id: "t1", name: "Keen", label: "Keen", uses: 1, active: true }],
      }),
    ),
  );
  return renderWithProviders(
    <TagDialog company="vdtc" rows={[makeRow(1)]} onDone={() => {}} onClose={() => {}} />,
    { me, route: "/c/vdtc/applicants", path: "/c/:company/applicants" },
  );
}

describe("TagDialog", () => {
  it("shows the server's message when the tag is switched off and keeps the dialog open", async () => {
    server.use(
      http.post("*/api/v1/c/vdtc/applications/app-1/tags", () =>
        problem(400, "TAG_SWITCHED_OFF", "This tag is switched off.", {
          fieldErrors: { name: ["This tag is switched off."] },
        }),
      ),
    );
    setup();
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Tag"), "Closed");
    await user.click(within(dialog).getByRole("button", { name: "Add tag" }));
    expect(await within(dialog).findByText("This tag is switched off.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
  });
});
