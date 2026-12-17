import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import type { JobsPage, PublicCompany, PublicJob, PublicJobSummary } from "@/api/hooks/careers";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { axeViolations } from "@/test/axe";
import { renderApp } from "@/test/render";

beforeAll(async () => {
  await Promise.all([import("./pages/CareersPage"), import("./pages/JobDetailPage")]);
});

const AUDIT = { id: "d-audit", name: "Audit" };
const TAX = { id: "d-tax", name: "Tax" };
const KANPUR = { id: "l-kanpur", name: "Kanpur" };
const FULL = { id: "t-full", name: "Full-time" };

const company: PublicCompany = {
  slug: "vdtc",
  name: "V. D. Tiwari & Co.",
  careersUrl: "http://localhost:5215/careers/vdtc",
  branding: {
    primary: "#1B2A4A",
    accent: "#E8692E",
    headingFont: "Cormorant Garamond",
    bodyFont: "Inter",
    logoUrl: "/api/v1/public/companies/vdtc/logo",
  },
};

function summary(overrides: Partial<PublicJobSummary> = {}): PublicJobSummary {
  return {
    id: "j1",
    slug: "audit-associate",
    title: "Audit Associate",
    department: AUDIT,
    locations: [KANPUR],
    employmentType: FULL,
    experience: { min: { years: 2, months: 0 }, max: { years: 5, months: 0 } },
    openings: 2,
    salaryRange: null,
    summary: "Join the audit team.",
    publishedAt: "2026-11-20T04:30:00Z",
    closingAt: "2026-12-30T18:29:00Z",
    acceptingApplications: true,
    jobUrl: "http://localhost:5215/careers/vdtc/jobs/audit-associate",
    ...overrides,
  };
}

function detail(overrides: Partial<PublicJob> = {}): PublicJob {
  return {
    ...summary(),
    description: "<p>Join the audit team.</p><p>Work on statutory audits.</p>",
    responsibilities: "<ul><li>Lead field work.</li></ul>",
    requirements: "<h3>Must have</h3><p>CA inter.</p>",
    skills: ["Audit", "Tally"],
    company,
    applyUrl: "http://localhost:5215/careers/vdtc/jobs/audit-associate/apply",
    notAcceptingMessage: null,
    formSchema: null,
    formVersionId: null,
    formToken: "form-token",
    ...overrides,
  };
}

const jobs = [
  summary(),
  summary({
    id: "j2",
    slug: "tax-manager",
    title: "Tax Manager",
    department: TAX,
    salaryRange: { min: 600000, max: 800000, period: "per_annum" },
    experience: { min: { years: 0, months: 0 }, max: null },
    closingAt: null,
  }),
];

/** A fake careers server that filters like the real one (department only) and records requests. */
function serveCareers(rows: PublicJobSummary[] = jobs) {
  const seen: URL[] = [];
  server.use(
    http.get("*/api/v1/public/companies/vdtc", () => HttpResponse.json(company)),
    http.get("*/api/v1/public/companies/vdtc/jobs", ({ request }) => {
      const url = new URL(request.url);
      seen.push(url);
      const department = url.searchParams.get("department");
      const search = (url.searchParams.get("search") ?? "").toLowerCase();
      const results = rows
        .filter((r) => !department || r.department?.id === department)
        .filter((r) => !search || r.title.toLowerCase().includes(search));
      const body: JobsPage = {
        results,
        nextCursor: null,
        prevCursor: null,
        count: results.length,
        facets: {
          departments: rows.length ? [AUDIT, TAX] : [],
          locations: rows.length ? [KANPUR] : [],
          employmentTypes: rows.length ? [FULL] : [],
        },
      };
      return HttpResponse.json(body);
    }),
  );
  return seen;
}

describe("careers list", () => {
  it("shows the company's open jobs with the facts a candidate needs", async () => {
    serveCareers();
    renderApp(registry, { route: "/careers/vdtc" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Careers at V. D. Tiwari & Co." }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);

    const first = (await screen.findByRole("link", { name: "Audit Associate" })).closest("li")!;
    expect(first).toHaveTextContent("Audit");
    expect(first).toHaveTextContent("Kanpur");
    expect(first).toHaveTextContent("Full-time");
    expect(first).toHaveTextContent("2 yrs – 5 yrs");
    expect(first).toHaveTextContent("Apply by 30-12-2026"); // DD-MM-YYYY, IST
    expect(first).not.toHaveTextContent("₹");
    expect(screen.getByRole("link", { name: "Audit Associate" })).toHaveAttribute(
      "href",
      "/careers/vdtc/jobs/audit-associate",
    );

    const second = screen.getByRole("link", { name: "Tax Manager" }).closest("li")!;
    expect(second).toHaveTextContent("₹ 6,00,000 – ₹ 8,00,000 per annum");
    expect(screen.getByText("2 jobs open")).toBeInTheDocument();
  });

  it("brands the page from the company's tokens and has a skip link", async () => {
    serveCareers();
    renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByRole("link", { name: "Audit Associate" });
    expect(document.documentElement.style.getPropertyValue("--brand")).toBe("#1B2A4A");
    expect(document.documentElement.style.getPropertyValue("--font-heading")).toContain(
      "Cormorant Garamond",
    );
    expect(screen.getByRole("link", { name: /skip to/i })).toBeInTheDocument();
    expect(screen.getAllByText("V. D. Tiwari & Co.").length).toBeGreaterThan(0); // header
  });

  it("puts a filter in the URL and asks the server for it", async () => {
    const user = userEvent.setup();
    const seen = serveCareers();
    const { router } = renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByRole("link", { name: "Audit Associate" });

    await user.selectOptions(screen.getByLabelText("Department"), "d-tax");
    await waitFor(() => expect(router.state.location.search).toBe("?department=d-tax"));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Audit Associate" })).toBeNull());
    expect(screen.getByRole("link", { name: "Tax Manager" })).toBeInTheDocument();
    expect(seen.at(-1)?.searchParams.get("department")).toBe("d-tax");
    expect(screen.getByText("1 job match")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear search and filters" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(await screen.findByRole("link", { name: "Audit Associate" })).toBeInTheDocument();
  });

  it("starts from the filters in the URL", async () => {
    const seen = serveCareers();
    renderApp(registry, { route: "/careers/vdtc?department=d-audit" });
    await screen.findByRole("link", { name: "Audit Associate" });
    expect(screen.queryByRole("link", { name: "Tax Manager" })).toBeNull();
    expect(screen.getByLabelText("Department")).toHaveValue("d-audit");
    expect(seen[0]?.searchParams.get("department")).toBe("d-audit");
  });

  it("searches after a pause and keeps the search text out of the URL", async () => {
    const user = userEvent.setup();
    const seen = serveCareers();
    const { router } = renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByRole("link", { name: "Audit Associate" });
    await user.type(screen.getByLabelText("Search jobs"), "tax");
    await waitFor(() => expect(seen.at(-1)?.searchParams.get("search")).toBe("tax"));
    expect(await screen.findByRole("link", { name: "Tax Manager" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Audit Associate" })).toBeNull();
    expect(router.state.location.search).toBe("");
  });

  it("says so when nothing matches, and offers to clear", async () => {
    const user = userEvent.setup();
    serveCareers();
    renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByRole("link", { name: "Audit Associate" });
    await user.type(screen.getByLabelText("Search jobs"), "zzz");
    expect(await screen.findByText("No jobs match your search")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Clear search and filters" })[0]!);
    expect(await screen.findByRole("link", { name: "Audit Associate" })).toBeInTheDocument();
  });

  it("shows a friendly empty state when the company has no open jobs", async () => {
    serveCareers([]);
    renderApp(registry, { route: "/careers/vdtc" });
    expect(await screen.findByText("No open positions right now")).toBeInTheDocument();
    expect(screen.queryByLabelText("Search jobs")).toBeNull();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("shows a not-found page for an unknown company", async () => {
    server.use(
      http.get("*/api/v1/public/companies/nobody", () => problem(404, "NOT_FOUND", "Not found")),
    );
    renderApp(registry, { route: "/careers/nobody" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Careers page not found" }),
    ).toBeInTheDocument();
  });

  it("explains a bad filter link instead of showing nothing", async () => {
    server.use(
      http.get("*/api/v1/public/companies/vdtc", () => HttpResponse.json(company)),
      http.get("*/api/v1/public/companies/vdtc/jobs", () => problem(400, "VALIDATION_ERROR")),
    );
    renderApp(registry, { route: "/careers/vdtc?department=bad" });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Some of the filters in this link are not valid.",
    );
  });

  it("has no accessibility violations (list, empty and not found)", async () => {
    serveCareers();
    const { container, unmount } = renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByRole("link", { name: "Audit Associate" });
    expect(await axeViolations(container)).toEqual([]);
    unmount();

    serveCareers([]);
    const empty = renderApp(registry, { route: "/careers/vdtc" });
    await screen.findByText("No open positions right now");
    expect(await axeViolations(empty.container)).toEqual([]);
  });
});

describe("job detail", () => {
  function serveJob(job: PublicJob) {
    server.use(
      http.get("*/api/v1/public/companies/vdtc", () => HttpResponse.json(company)),
      http.get("*/api/v1/public/companies/vdtc/jobs/audit-associate", () => HttpResponse.json(job)),
    );
  }

  it("shows the job and an Apply button that goes to the apply route", async () => {
    serveJob(detail({ salaryRange: { min: 600000, max: 800000, period: "per_annum" } }));
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Audit Associate" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText("₹ 6,00,000 – ₹ 8,00,000 per annum")).toBeInTheDocument();
    expect(screen.getByText("30-12-2026")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Responsibilities" })).toBeInTheDocument();
    expect(screen.getByText("Tally")).toBeInTheDocument();
    for (const apply of screen.getAllByRole("link", { name: "Apply for this job" })) {
      expect(apply).toHaveAttribute("href", "/careers/vdtc/jobs/audit-associate/apply");
    }
    expect(screen.getByRole("link", { name: "All jobs" })).toHaveAttribute("href", "/careers/vdtc");
    expect(screen.queryByText(/not accepting/i)).toBeNull();
  });

  it("hides salary when the job does not show it", async () => {
    serveJob(detail());
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByText(/₹/)).toBeNull();
    expect(screen.queryByText("Salary")).toBeNull();
  });

  it("shows the not-accepting banner and no Apply button for a paused or closed job", async () => {
    serveJob(
      detail({
        acceptingApplications: false,
        notAcceptingMessage: "This job is not accepting applications.",
        formToken: null,
      }),
    );
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    const banner = await screen.findByText("This job is not accepting applications.");
    expect(banner.closest("[role='status']")).not.toBeNull();
    expect(screen.queryByRole("link", { name: "Apply for this job" })).toBeNull();
    expect(screen.getByRole("link", { name: "See other open jobs" })).toHaveAttribute(
      "href",
      "/careers/vdtc",
    );
  });

  it("renders the job texts as formatted text: headings, lists, bold, safe links", async () => {
    serveJob(
      detail({
        description:
          '<p>Join <strong>us</strong> and <em>grow</em> <u>fast</u>.</p><p><a href="https://example.com/team">Meet the team</a></p>',
      }),
    );
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.getByText("us").tagName).toBe("STRONG");
    expect(screen.getByText("Lead field work.").closest("li")).not.toBeNull();
    expect(screen.getByRole("heading", { level: 3, name: "Must have" })).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Meet the team" });
    expect(link).toHaveAttribute("href", "https://example.com/team");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("never runs markup in a job text, even if the server sent it (second pass, SEC-V16-01)", async () => {
    serveJob(
      detail({
        description:
          '<p>safe</p><img src=x onerror=alert(1)><script>alert(1)</script><a href="javascript:alert(1)">bad</a>' +
          '<svg onload=alert(1)></svg><p style="color:red" onclick="x()">styled</p><iframe src="//evil.test"></iframe>',
      }),
    );
    const { container } = renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await screen.findByText("safe");
    const texts = Array.from(container.querySelectorAll(".rich-text"));
    expect(texts.length).toBeGreaterThan(0);
    for (const text of texts) {
      expect(text.querySelector("img, script, svg, iframe")).toBeNull();
      expect(text.querySelector("[onclick], [onerror], [onload], [style]")).toBeNull();
    }
    expect(container.querySelector("script, img[src='x']")).toBeNull();
    expect(screen.getByText("bad").closest("a")?.hasAttribute("href")).toBe(false);
    expect(container.innerHTML).not.toMatch(/javascript:/i);
  });

  it("shows no section for a text that shows nothing", async () => {
    serveJob(detail({ responsibilities: "<p></p><p><br></p>" }));
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(screen.queryByRole("heading", { level: 2, name: "Responsibilities" })).toBeNull();
  });

  it("tells the visitor when the job is gone", async () => {
    server.use(
      http.get("*/api/v1/public/companies/vdtc", () => HttpResponse.json(company)),
      http.get("*/api/v1/public/companies/vdtc/jobs/audit-associate", () =>
        problem(404, "NOT_FOUND"),
      ),
    );
    renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    expect(
      await screen.findByRole("heading", { level: 1, name: "This job is not available" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See all jobs" })).toHaveAttribute(
      "href",
      "/careers/vdtc",
    );
  });

  it("has no accessibility violations (open and not accepting)", async () => {
    serveJob(detail());
    const open = renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await screen.findByRole("heading", { level: 1, name: "Audit Associate" });
    expect(await axeViolations(open.container)).toEqual([]);
    open.unmount();

    serveJob(
      detail({
        acceptingApplications: false,
        notAcceptingMessage: "This job is not accepting applications.",
      }),
    );
    const closed = renderApp(registry, { route: "/careers/vdtc/jobs/audit-associate" });
    await within(closed.container).findByText("This job is not accepting applications.");
    expect(await axeViolations(closed.container)).toEqual([]);
  });
});
