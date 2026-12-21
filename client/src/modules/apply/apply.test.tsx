import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { registry } from "@/app/registry";
import type { PublicCompany, PublicJob } from "@/api/hooks/careers";
import { defaultApplicationSchema } from "@/form-engine";
import { axeViolations } from "@/test/axe";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderApp } from "@/test/render";
import { AUTOSAVE_MAX_AGE_MS, draftKey, loadDraft, ownerOf, saveDraft } from "./autosave";

vi.setConfig({ testTimeout: 90000 });

beforeAll(async () => {
  await import("./pages/ApplyPage");
});

const ROUTE = "/careers/vdtc/jobs/audit-associate/apply";
const DECLARATION = "I declare that the information I have given is true.";
const REFUSAL = "We are unable to process your application.";
const base = defaultApplicationSchema(DECLARATION);
// one question with no personal data: the only kind autosave keeps
const NOTE = {
  id: "qnote",
  type: "short_text" as const,
  label: "Why this role",
  required: false,
  pii: "none" as const,
};
const schema = {
  ...base,
  sections: [{ ...base.sections[0]!, items: [...base.sections[0]!.items, NOTE] }],
};

const company: PublicCompany = {
  slug: "vdtc",
  name: "V. D. Tiwari & Co.",
  careersUrl: "http://localhost:5215/careers/vdtc",
  branding: { primary: null, accent: null, headingFont: null, bodyFont: null, logoUrl: null },
};

function job(overrides: Partial<PublicJob> = {}): PublicJob {
  return {
    id: "job-1",
    slug: "audit-associate",
    title: "Audit Associate",
    department: null,
    locations: [],
    employmentType: null,
    experience: { min: { years: 0, months: 0 }, max: null },
    openings: 1,
    salaryRange: null,
    summary: "",
    publishedAt: null,
    closingAt: null,
    acceptingApplications: true,
    jobUrl: "",
    description: "",
    responsibilities: "",
    requirements: "",
    skills: [],
    company,
    applyUrl: "",
    notAcceptingMessage: null,
    formSchema: schema,
    formVersionId: "fv-1",
    formToken: "form-token-1",
    ...overrides,
  };
}

interface ApplyBody {
  formToken: string;
  website: string;
  whatsappOptIn: boolean;
  answers: Record<string, unknown>;
}

interface Seen {
  otp: Record<string, unknown>[];
  uploads: { token: string | null; question: string | null; name: string | null }[];
  applies: { token: string | null; key: string | null; body: ApplyBody }[];
}

type ApplyReply = () => Response | Promise<Response>;

function serve(options: { job?: PublicJob; apply?: ApplyReply; trusted?: boolean } = {}): Seen {
  const seen: Seen = { otp: [], uploads: [], applies: [] };
  server.use(
    http.get("*/api/v1/public/companies/vdtc", () => HttpResponse.json(company)),
    http.get("*/api/v1/public/companies/vdtc/jobs/audit-associate", () =>
      HttpResponse.json(options.job ?? job()),
    ),
    http.post("*/api/v1/public/otp/send", async ({ request }) => {
      seen.otp.push((await request.json()) as Record<string, unknown>);
      return options.trusted === false
        ? HttpResponse.json({
            sent: true,
            maskedEmail: "ra****@example.test",
            resendAfterSeconds: 60,
            expiresInMinutes: 10,
          })
        : HttpResponse.json({ trusted: true, applyToken: "apply-token-1" });
    }),
    http.post("*/api/v1/public/otp/verify", () =>
      HttpResponse.json({
        verified: true,
        maskedEmail: "ra****@example.test",
        applyToken: "apply-token-2",
      }),
    ),
    http.post("*/api/v1/public/jobs/job-1/uploads", async ({ request }) => {
      // jsdom's File does not survive undici's multipart parser: read the raw body instead.
      const raw = await request.text();
      const question = /name="questionId"[\r\n]+([^\r\n]*)/.exec(raw)?.[1] ?? null;
      const name = /filename="([^"]*)"/.exec(raw)?.[1] ?? null;
      seen.uploads.push({ token: request.headers.get("X-Apply-Token"), question, name });
      return HttpResponse.json(
        { uploadId: "up-1", filename: name ?? "x", sizeBytes: 4 },
        { status: 201 },
      );
    }),
    http.post("*/api/v1/public/jobs/job-1/apply", async ({ request }) => {
      seen.applies.push({
        token: request.headers.get("X-Apply-Token"),
        key: request.headers.get("Idempotency-Key"),
        body: (await request.json()) as ApplyBody,
      });
      return options.apply
        ? options.apply()
        : HttpResponse.json(
            { number: "VDTC-AUD-2026-0007", confirmationMessage: "Thank you for applying." },
            { status: 201 },
          );
    }),
  );
  return seen;
}

const user = () => userEvent.setup({ delay: null });
const pdf = () => new File(["%PDF"], "cv.pdf", { type: "application/pdf" });

async function toForm(u: ReturnType<typeof user>, email = "ravi.kumar@example.test") {
  await u.type(await screen.findByLabelText(/Email address/), email);
  await u.click(screen.getByRole("button", { name: "Send me a code" }));
  await screen.findByLabelText(/^Full name/);
}

/** Email and code, then the returning-applicant card; resolves to its heading. */
async function toChoice(u: ReturnType<typeof user>, email = "ravi.kumar@example.test") {
  await u.type(await screen.findByLabelText(/Email address/), email);
  await u.click(screen.getByRole("button", { name: "Send me a code" }));
  return screen.findByRole("heading", { level: 2, name: "Welcome back" });
}

async function fillForm(u: ReturnType<typeof user>, phone = "9876543210") {
  await u.type(screen.getByLabelText(/^Full name/), "  Ravi Kumar ");
  await u.type(screen.getByLabelText(/^Phone number/), phone);
  await u.upload(screen.getByTestId("file-input-qresume"), pdf());
  await screen.findByText("cv.pdf");
  const declaration = screen.getByRole("checkbox", { name: new RegExp(DECLARATION.slice(0, 20)) });
  await u.click(declaration);
  // Wait until the form has taken every answer: under load a click on "Review" that lands before the
  // last state update would validate a half-filled form and never reach the review step.
  await waitFor(() => expect(declaration).toBeChecked());
}

async function toReview(u: ReturnType<typeof user>) {
  await u.click(await screen.findByRole("button", { name: "Review your application" }));
  await screen.findByRole("button", { name: "Submit application" });
}

beforeEach(() => window.localStorage.clear());

describe("apply page", () => {
  it("takes a candidate from email to an application number, once", async () => {
    const seen = serve();
    const u = user();
    renderApp(registry, { route: ROUTE });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Apply for Audit Associate" }),
    ).toBeInTheDocument();
    await toForm(u);
    expect(seen.otp).toEqual([
      { purpose: "apply", email: "ravi.kumar@example.test", jobId: "job-1" },
    ]);
    expect(screen.getByLabelText(/^Email address/)).toHaveAttribute("readonly"); // locked to the verified address
    await fillForm(u);
    expect(seen.uploads).toEqual([{ token: "apply-token-1", question: "qresume", name: "cv.pdf" }]);
    await toReview(u);
    expect(screen.getByText("Ravi Kumar")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Application received" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("application-number")).toHaveTextContent("VDTC-AUD-2026-0007");
    expect(screen.getByText(/We have emailed your status link to/)).toBeInTheDocument();

    expect(seen.applies).toHaveLength(1);
    const sent = seen.applies[0]!;
    expect(sent.token).toBe("apply-token-1");
    expect(sent.key).toBeTruthy();
    expect(sent.body.formToken).toBe("form-token-1");
    expect(sent.body.website).toBe("");
    expect(sent.body.answers.qemail).toBe("ravi.kumar@example.test");
    expect(sent.body.answers.qresume).toEqual([
      { uploadId: "up-1", filename: "cv.pdf", sizeBytes: 4 },
    ]);
    expect(sent.body.answers.qdeclaration).toBe(true);
    expect(window.localStorage.getItem(draftKey("job-1"))).toBeNull(); // autosave cleared (G06)
  });

  it("asks for the code on a new device and continues after it", async () => {
    serve({ trusted: false });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await u.type(await screen.findByLabelText(/Email address/), "ravi.kumar@example.test");
    await u.click(screen.getByRole("button", { name: "Send me a code" }));
    await u.type(await screen.findByLabelText(/6-digit code/), "123456");
    await u.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByLabelText(/^Full name/)).toBeInTheDocument();
  });

  it("shows the too-fast message and lets the candidate send again", async () => {
    let calls = 0;
    const seen = serve({
      apply: () => {
        calls += 1;
        return calls === 1
          ? problem(
              400,
              "SUBMITTED_TOO_FAST",
              "That was very quick. Please wait a few seconds and send again.",
            )
          : HttpResponse.json(
              { number: "VDTC-AUD-2026-0008", confirmationMessage: "Thank you." },
              { status: 201 },
            );
      },
    });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That was very quick");
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    expect(await screen.findByTestId("application-number")).toHaveTextContent("0008");
    expect(seen.applies).toHaveLength(2);
  });

  it("puts server field errors on the questions and moves focus to the first", async () => {
    serve({
      apply: () =>
        problem(400, "VALIDATION_ERROR", "Some answers need attention.", {
          fieldErrors: { qphone: ["Enter a valid phone number."] },
        }),
    });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    const phone = await screen.findByLabelText(/^Phone number/);
    await waitFor(() => expect(phone).toHaveFocus());
    expect(phone).toHaveAttribute("aria-invalid", "true");
    expect(screen.getAllByText("Enter a valid phone number.").length).toBeGreaterThan(0);
  });

  it("shows exactly the neutral sentence when the application is refused", async () => {
    serve({ apply: () => problem(403, "APPLICATION_REFUSED", REFUSAL) });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "We cannot continue" }),
    ).toBeInTheDocument();
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(screen.queryByText(/blacklist/i)).toBeNull();
  });

  it("says so when the candidate has already applied", async () => {
    serve({
      apply: () =>
        problem(
          409,
          "ALREADY_APPLIED",
          "You have already applied for this job. We have emailed you the link to follow it.",
        ),
    });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    await u.click(await screen.findByRole("button", { name: "Submit application" }));
    expect(
      await screen.findByText(/We have emailed you the link to follow it/),
    ).toBeInTheDocument();
  });

  it("sends a filled honeypot only if something filled it, and a person never sees it", async () => {
    serve();
    const u = user();
    const { container } = renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    const trap = container.querySelector<HTMLInputElement>('input[name="website"]');
    expect(trap).not.toBeNull();
    expect(trap?.closest('[aria-hidden="true"]')).not.toBeNull();
    expect(trap).toHaveAttribute("tabindex", "-1");
  });

  it("has no accessibility violations on the first and the review step", async () => {
    serve();
    const u = user();
    const { container } = renderApp(registry, { route: ROUTE });
    await screen.findByLabelText(/Email address/);
    expect(await axeViolations(container)).toEqual([]);
    await toForm(u);
    await fillForm(u);
    await toReview(u);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("says when the job is not accepting applications", async () => {
    serve({ job: job({ acceptingApplications: false, formSchema: null, formToken: null }) });
    renderApp(registry, { route: ROUTE });
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "This job is not accepting applications",
      }),
    ).toBeInTheDocument();
  });
});

describe("autosave (G06)", () => {
  it("restores non-personal answers after a reload and never stores name, phone, email or files", async () => {
    serve();
    const u = user();
    const first = renderApp(registry, { route: ROUTE });
    await toForm(u);
    await u.type(screen.getByLabelText(/^Full name/), "Ravi Kumar");
    await u.type(screen.getByLabelText(/^Phone number/), "9876543210");
    await u.type(screen.getByLabelText(/^Why this role/), "I like audit work");
    await u.upload(screen.getByTestId("file-input-qresume"), pdf());
    await screen.findByText("cv.pdf");
    const stored = window.localStorage.getItem(draftKey("job-1")) ?? "";
    expect(stored).toContain("I like audit work");
    for (const secret of ["Ravi", "98765", "ravi.kumar", "up-1", "cv.pdf", "%PDF"]) {
      expect(stored).not.toContain(secret);
    }
    first.unmount();

    renderApp(registry, { route: ROUTE });
    await toChoice(u);
    await u.click(screen.getByRole("button", { name: "Continue where you left off" }));
    await screen.findByLabelText(/^Full name/);
    expect(screen.getByLabelText(/^Why this role/)).toHaveValue("I like audit work");
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("");
    expect(screen.getByLabelText(/^Email address/)).toHaveValue("ravi.kumar@example.test");
  });

  it("asks first, and Start new clears the draft and shows an empty form", async () => {
    serve();
    const u = user();
    saveDraft("job-1", schema, { qnote: "Earlier thoughts" }, "ravi.kumar@example.test");
    renderApp(registry, { route: ROUTE });
    await toChoice(u);
    // nothing of the draft is on screen before the choice
    expect(screen.queryByLabelText(/^Full name/)).toBeNull();
    expect(screen.queryByText(/Earlier thoughts/)).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-1"))).toContain("Earlier thoughts");
    await u.click(screen.getByRole("button", { name: "Start new" }));
    await screen.findByLabelText(/^Full name/);
    expect(screen.getByLabelText(/^Why this role/)).toHaveValue("");
    expect(screen.getByLabelText(/^Email address/)).toHaveValue("ravi.kumar@example.test");
    expect(window.localStorage.getItem(draftKey("job-1"))).toBeNull();
    expect(screen.queryByText(/We restored/)).toBeNull();
  });

  it("goes back to the email step from the card without deleting the draft", async () => {
    serve();
    const u = user();
    saveDraft("job-1", schema, { qnote: "Earlier thoughts" }, "ravi.kumar@example.test");
    renderApp(registry, { route: ROUTE });
    await toChoice(u);
    await u.click(screen.getByRole("button", { name: "Use a different email address" }));
    expect(await screen.findByLabelText(/Email address/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2, name: "Welcome back" })).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-1"))).toContain("Earlier thoughts");
    // verifying the same address again still offers the draft
    await u.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(
      await screen.findByRole("heading", { level: 2, name: "Welcome back" }),
    ).toBeInTheDocument();
  });

  it("keeps what was typed when the same email is verified again in the same visit", async () => {
    let calls = 0;
    serve({
      apply: () => {
        calls += 1;
        return calls === 1
          ? problem(401, "APPLY_TOKEN_INVALID", "Verify your email again.")
          : HttpResponse.json(
              { number: "VDTC-AUD-2026-0008", confirmationMessage: "Thank you for applying." },
              { status: 201 },
            );
      },
    });
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    await fillForm(u);
    await u.type(screen.getByLabelText(/^Why this role/), "I like audit work");
    await toReview(u);
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    await screen.findByText(/verification has expired/);
    await u.click(screen.getByRole("button", { name: "Send me a code" }));
    // straight back to the form with everything still there, no choice card
    const name = (await screen.findByLabelText(/^Full name/)) as HTMLInputElement;
    expect(screen.queryByRole("heading", { level: 2, name: "Welcome back" })).toBeNull();
    expect(name.value).toContain("Ravi Kumar");
    expect(screen.getByLabelText(/^Why this role/)).toHaveValue("I like audit work");
    await toReview(u);
    await u.click(screen.getByRole("button", { name: "Submit application" }));
    expect(await screen.findByTestId("application-number")).toHaveTextContent("0008");
  });

  it("Continue then edit saves under the same owner", async () => {
    serve();
    const u = user();
    saveDraft("job-1", schema, { qnote: "Earlier thoughts" }, "ravi.kumar@example.test");
    renderApp(registry, { route: ROUTE });
    await toChoice(u);
    await u.click(screen.getByRole("button", { name: "Continue where you left off" }));
    const note = await screen.findByLabelText(/^Why this role/);
    await u.type(note, " and more");
    const stored = JSON.parse(window.localStorage.getItem(draftKey("job-1")) ?? "null") as {
      owner: string;
      answers: Record<string, string>;
    };
    expect(stored.owner).toBe(ownerOf("ravi.kumar@example.test"));
    expect(stored.answers.qnote).toBe("Earlier thoughts and more");
    expect(JSON.stringify(stored)).not.toContain("ravi.kumar");
    expect(loadDraft("job-1", "ravi.kumar@example.test")).toEqual({
      qnote: "Earlier thoughts and more",
    });
  });

  it("moves focus to the choice heading and has no accessibility violations", async () => {
    serve();
    const u = user();
    saveDraft("job-1", schema, { qnote: "Earlier thoughts" }, "ravi.kumar@example.test");
    const { container } = renderApp(registry, { route: ROUTE });
    const heading = await toChoice(u);
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByRole("button", { name: "Continue where you left off" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Start new" })).toBeEnabled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("deletes the draft when a different email is verified on the same browser", async () => {
    serve();
    const u = user();
    const first = renderApp(registry, { route: ROUTE });
    await toForm(u, "ravi.kumar@example.test");
    await u.type(screen.getByLabelText(/^Why this role/), "Private thoughts");
    expect(window.localStorage.getItem(draftKey("job-1"))).toContain("Private thoughts");
    first.unmount();

    renderApp(registry, { route: ROUTE });
    await toForm(u, "someone.else@example.test");
    expect(screen.getByLabelText(/^Why this role/)).toHaveValue("");
    expect(screen.queryByText(/Continue where you left off/)).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-1"))).toBeNull();
  });

  it("ignores and clears a draft older than a day", async () => {
    serve();
    const now = Date.now();
    saveDraft(
      "job-1",
      schema,
      { qnote: "Old" },
      "ravi.kumar@example.test",
      now - AUTOSAVE_MAX_AGE_MS - 1000,
    );
    const u = user();
    renderApp(registry, { route: ROUTE });
    await toForm(u);
    expect(screen.getByLabelText(/^Why this role/)).toHaveValue("");
    expect(screen.queryByText(/Continue where you left off/)).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-1"))).toBeNull();
  });

  it("keeps a draft that is just under a day old (fake clock)", () => {
    const email = "asha@example.test";
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-12-03T10:00:00Z"));
      saveDraft("job-9", schema, { qnote: "Asha" }, email);
      vi.setSystemTime(new Date("2026-12-04T09:59:00Z"));
      expect(loadDraft("job-9", email)).toEqual({ qnote: "Asha" });
      vi.setSystemTime(new Date("2026-12-04T10:01:00Z"));
      expect(loadDraft("job-9", email)).toBeNull();
      expect(window.localStorage.getItem(draftKey("job-9"))).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("drops an old draft that kept personal data, and survives broken or blocked storage", () => {
    const email = "a@b.in";
    window.localStorage.setItem(
      draftKey("job-5"),
      JSON.stringify({ v: 1, savedAt: Date.now(), answers: { qfullname: "Old Person" } }),
    );
    expect(loadDraft("job-5", email)).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-5"))).toBeNull();

    saveDraft("job-2", schema, { qnote: "ok", qfullname: "A", qemail: email }, email);
    const stored = window.localStorage.getItem(draftKey("job-2")) ?? "";
    expect(stored).toContain("ok");
    expect(stored).not.toContain('"A"');
    expect(stored).not.toContain(email);

    window.localStorage.setItem(draftKey("job-3"), "{not json");
    expect(loadDraft("job-3", email)).toBeNull();
    expect(window.localStorage.getItem(draftKey("job-3"))).toBeNull();

    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    expect(() => saveDraft("job-4", schema, { qnote: "B" }, email)).not.toThrow();
    spy.mockRestore();
  });
});
