import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { CompanySettings } from "@/api/hooks/companies";
import { axeViolations } from "@/test/axe";
import { makeCompany, makeMe } from "@/test/fixtures";
import { sessionHandlers } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { BrandingCard } from "./components/BrandingCard";

vi.setConfig({ testTimeout: 20_000, hookTimeout: 60_000 });

const me = () =>
  makeMe({ companies: [makeCompany({ permissions: ["companies.manage"], roles: ["hr_admin"] })] });

const settings: CompanySettings = {
  id: "c1",
  slug: "vdtc",
  name: "V. D. Tiwari & Co.",
  legalName: "V. D. Tiwari & Co.",
  code: "VDTC",
  address: "",
  brandTokens: {
    primary: "#1B2A4A",
    accent: "#E8692E",
    headingFont: "Cormorant Garamond",
    bodyFont: "Inter",
  },
  declarationText: "I declare that the information I have given is true and complete.",
  logoUrl: null,
  setupComplete: true,
  updatedAt: "2026-12-01T09:00:00Z",
};

const draw = () =>
  renderWithProviders(<BrandingCard company="vdtc" settings={settings} />, {
    route: "/c/vdtc/settings/company",
    path: "/c/:company/settings/company",
    me: me(),
  });

const header = () => within(screen.getByLabelText("Branding preview")).getByText(settings.name);

describe("BrandingCard colour fields", () => {
  it("keeps picker, hex text and preview in sync and saves the picked colour", async () => {
    const bodies: unknown[] = [];
    server.use(
      ...sessionHandlers(me()),
      http.patch("*/api/v1/c/vdtc/settings", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ ...settings, updatedAt: "2026-12-01T09:05:00Z" });
      }),
    );
    const u = userEvent.setup({ delay: null });
    draw();
    const primary = screen.getByLabelText(/^Primary colour/);
    expect(header().parentElement).toHaveStyle({ background: "rgb(27, 42, 74)" });

    fireEvent.change(screen.getByLabelText("Pick primary colour"), {
      target: { value: "#0a7d3b" },
    });
    expect(primary).toHaveValue("#0A7D3B");
    expect(header().parentElement).toHaveStyle({ background: "rgb(10, 125, 59)" });

    const accent = screen.getByLabelText(/^Accent colour/);
    await u.clear(accent);
    await u.type(accent, "#112233");
    expect(screen.getByLabelText("Pick accent colour")).toHaveValue("#112233");

    await u.click(screen.getByRole("button", { name: "Save branding" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ brandTokens: { primary: "#0A7D3B", accent: "#112233" } });
  });

  it("shows the existing error for bad hex and does not save", async () => {
    let saved = 0;
    server.use(
      ...sessionHandlers(me()),
      http.patch("*/api/v1/c/vdtc/settings", () => {
        saved += 1;
        return HttpResponse.json(settings);
      }),
    );
    const u = userEvent.setup({ delay: null });
    draw();
    const primary = screen.getByLabelText(/^Primary colour/);
    await u.clear(primary);
    await u.type(primary, "blue");
    await u.click(screen.getByRole("button", { name: "Save branding" }));
    expect(await screen.findByText("Use six digits, for example #1B2A4A")).toBeInTheDocument();
    expect(saved).toBe(0);
    expect(screen.getByLabelText("Pick primary colour")).toHaveValue("#1b2a4a");
  });

  it("has no accessibility violations", async () => {
    server.use(...sessionHandlers(me()));
    const { container } = draw();
    expect(await axeViolations(container)).toEqual([]);
  });
});
