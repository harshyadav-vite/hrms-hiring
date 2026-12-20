import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithDataRouter } from "@/test/render";
import { listBody, techAdminMe } from "@/modules/admin-companies/testData";
import { CompanySwitcher } from "./CompanySwitcher";

vi.setConfig({ testTimeout: 90_000 }); // heavy MUI menus and dialogs; never below the global 30 s

beforeEach(() => {
  server.use(
    http.get("*/api/v1/admin/companies", () => HttpResponse.json(listBody([]))),
    http.get("*/api/v1/users", () => HttpResponse.json(listBody([]))),
  );
});

describe("CompanySwitcher: New company", () => {
  it("shows for a technical admin even with one company, and opens the wizard", async () => {
    const user = userEvent.setup();
    renderWithDataRouter(<CompanySwitcher />, {
      me: techAdminMe(["vdtc"]),
      route: "/c/vdtc/jobs",
    });
    await user.click(screen.getByRole("button", { name: /Company:/ }));
    await user.click(await screen.findByRole("menuitem", { name: /New company/ }));
    expect(await screen.findByRole("dialog", { name: "New company" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Step 1 of 4/ })).toBeInTheDocument();
  });

  it("lists the companies first and New company last", async () => {
    const user = userEvent.setup();
    renderWithDataRouter(<CompanySwitcher />, { me: techAdminMe(), route: "/c/vdtc/jobs" });
    await user.click(screen.getByRole("button", { name: /Company:/ }));
    const items = await screen.findAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual([
      expect.stringContaining("VDTC"),
      expect.stringContaining("VITE"),
      expect.stringContaining("New company"),
    ]);
  });

  it("is absent for a user with one company who is not a technical admin", () => {
    renderWithDataRouter(<CompanySwitcher />, { me: makeMe(), route: "/c/vdtc/jobs" });
    expect(screen.queryByRole("button", { name: /Company:/ })).not.toBeInTheDocument();
  });

  it("never offers New company to a user with several companies who is not a technical admin", async () => {
    let adminCalls = 0;
    server.use(
      http.all("*/api/v1/admin/*", () => {
        adminCalls += 1;
        return HttpResponse.json({}, { status: 403 });
      }),
    );
    const user = userEvent.setup();
    renderWithDataRouter(<CompanySwitcher />, {
      me: makeMe({ companies: [makeCompany({ slug: "vdtc" }), makeCompany({ slug: "vite" })] }),
      route: "/c/vdtc/jobs",
    });
    await user.click(screen.getByRole("button", { name: /Company:/ }));
    await waitFor(() => expect(screen.getAllByRole("menuitem")).toHaveLength(2));
    expect(screen.queryByRole("menuitem", { name: /New company/ })).not.toBeInTheDocument();
    // Nothing of the admin area is requested for them (no companies list, no availability check).
    expect(adminCalls).toBe(0);
  });
});
