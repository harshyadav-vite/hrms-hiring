import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { RehireDefaults } from "@/api/hooks/jobs";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { navItems } from "./nav";
import { routes } from "./routes";
import RehireDefaultsPage from "./pages/RehireDefaultsPage";

vi.setConfig({ testTimeout: 20_000 });

const URL = "*/api/v1/c/vdtc/settings/rehire-defaults";

const defaults = (over: Partial<RehireDefaults> = {}): RehireDefaults => ({
  stageTemplate: null,
  formTemplate: null,
  visibility: "link_only",
  updatedAt: "2026-12-16T09:00:00Z",
  options: {
    stageTemplates: [{ id: "st1", name: "Rehire flow" }],
    formTemplates: [{ id: "ft1", name: "Short form" }],
  },
  noTestSet: true,
  ...over,
});

function setup(initial = defaults()) {
  server.use(http.get(URL, () => HttpResponse.json(initial)));
  return renderWithProviders(<RehireDefaultsPage />, {
    me: makeMe({ companies: [makeCompany({ permissions: ["jobs.defaults.manage"] })] }),
    route: "/c/vdtc/settings/rehire-defaults",
    path: "/c/:company/settings/rehire-defaults",
  });
}

describe("rehire defaults page", () => {
  it("is gated by jobs.defaults.manage in the route and the Hiring setup nav", () => {
    expect(routes.find((r) => r.path === "settings/rehire-defaults")?.permission).toBe(
      "jobs.defaults.manage",
    );
    const item = navItems.find((n) => n.id === "rehire-defaults");
    expect(item?.permission).toBe("jobs.defaults.manage");
    expect(item?.section).toBe("Hiring setup");
  });

  it("shows the three choices, the no-test-set note and passes axe", async () => {
    const view = setup();
    expect(await screen.findByRole("heading", { name: "Rehire defaults" })).toBeInTheDocument();
    expect(await screen.findByRole("combobox", { name: /Stage template/ })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /Application form/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Link only/ })).toBeChecked();
    expect(screen.getByText(/Rehire jobs get no test set unless you add one/)).toBeInTheDocument();
    expect(await axeViolations(view.container)).toEqual([]);
  });

  it("saves the chosen values", async () => {
    setup();
    let body: unknown;
    server.use(
      http.put(URL, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(defaults({ visibility: "internal" }));
      }),
    );
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: /Stage template/ }),
      "st1",
    );
    await user.selectOptions(screen.getByRole("combobox", { name: /Application form/ }), "ft1");
    await user.click(screen.getByRole("radio", { name: /Internal/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(body).toMatchObject({
        stageTemplateId: "st1",
        formTemplateId: "ft1",
        visibility: "internal",
        expectedUpdatedAt: "2026-12-16T09:00:00Z",
      }),
    );
  });

  it("shows a server refusal and creates the standard short form", async () => {
    setup();
    server.use(
      http.put(URL, () => problem(400, "VALIDATION_ERROR", "Choose one of your stage templates.")),
      http.post(`${URL}/standard-form`, () =>
        HttpResponse.json(
          defaults({
            formTemplate: { id: "ft2", name: "Rehire - short form" },
            options: {
              stageTemplates: [{ id: "st1", name: "Rehire flow" }],
              formTemplates: [
                { id: "ft1", name: "Short form" },
                { id: "ft2", name: "Rehire - short form" },
              ],
            },
          }),
          { status: 201 },
        ),
      ),
    );
    const user = userEvent.setup();
    await screen.findByRole("combobox", { name: /Stage template/ });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Choose one of your stage templates.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create a standard short form" }));
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: /Application form/ })).toHaveValue("ft2"),
    );
  });

  it("keeps unsaved stage and visibility choices when the standard form is created", async () => {
    setup();
    server.use(
      http.post(`${URL}/standard-form`, () =>
        HttpResponse.json(
          defaults({
            formTemplate: { id: "ft2", name: "Rehire - short form" },
            options: {
              stageTemplates: [{ id: "st1", name: "Rehire flow" }],
              formTemplates: [
                { id: "ft1", name: "Short form" },
                { id: "ft2", name: "Rehire - short form" },
              ],
            },
          }),
          { status: 201 },
        ),
      ),
    );
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByRole("combobox", { name: /Stage template/ }),
      "st1",
    );
    await user.click(screen.getByRole("radio", { name: /Internal/ }));
    await user.click(screen.getByRole("button", { name: "Create a standard short form" }));
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: /Application form/ })).toHaveValue("ft2"),
    );
    expect(screen.getByRole("combobox", { name: /Stage template/ })).toHaveValue("st1");
    expect(screen.getByRole("radio", { name: /Internal/ })).toBeChecked();
  });
});
