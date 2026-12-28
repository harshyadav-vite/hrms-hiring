import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import dayjs from "dayjs";
import { delay, http, HttpResponse } from "msw";
import type { ReactElement } from "react";
import { api } from "@/api/client";
import {
  LETTER_REQUEST_TIMEOUT_MS,
  type LetterPreview,
  type OfferLetterRow,
  type OfferLetters,
  type OfferSection,
} from "@/api/hooks/offers";
import { makeCompany, makeMe } from "@/test/fixtures";
import { axeViolations } from "@/test/axe";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { makeDetail, makeRow } from "@/modules/pipeline/testData";
import { applicantActions } from "./applicantActions";
import { applicantTabs } from "./applicantTabs";
import { OfferStatusSection } from "./OfferStatusSection";
import { OfferTab } from "./OfferTab";
import { PREPARING_MESSAGE, ReleaseDialog } from "./ReleaseDialog";
import { statusSections } from "./statusSections";

vi.setConfig({ testTimeout: 30_000 });

// pdf.js needs a real browser; the viewer's own tests cover it. Here it is a stub.
vi.mock("@/shared/components/viewer", async (importActual) => {
  const actual = await importActual<typeof import("@/shared/components/viewer")>();
  return {
    ...actual,
    DocumentViewer: ({ title, download }: { title: string; download?: () => Promise<void> }) => (
      <div data-testid="viewer">
        <span>{title}</span>
        {download ? (
          <button type="button" onClick={() => void download()}>
            Download file
          </button>
        ) : null}
      </div>
    ),
  };
});

const HM = ["offers.view", "offers.release", "messages.history.view"];
const HR = ["offers.view", "hiring_record.view"];

function wrap(ui: ReactElement, permissions: string[]) {
  return renderWithProviders(ui, {
    route: "/c/vdtc/applicants",
    path: "/c/:company/applicants",
    me: makeMe({ companies: [makeCompany({ permissions })] }),
  });
}

const plus = (days: number) => dayjs().add(days, "day").format("DD-MM-YYYY");

function letter(over: Partial<OfferLetterRow> = {}): OfferLetterRow {
  return {
    id: "let-1",
    referenceNo: "VDTC/OFR/2026-27/0001",
    state: "released",
    designation: "Audit Associate",
    joiningDate: "2027-01-05",
    acceptBy: "2026-12-12",
    overdue: false,
    releasedAt: "2026-12-04T05:00:00Z",
    releasedByName: "Hari Manager",
    documentId: "doc-1",
    templateName: "Standard offer",
    templateVersion: 1,
    supersedesId: null,
    reviseReason: "",
    withdrawReason: "",
    withdrawnAt: null,
    respondedAt: null,
    responseReason: "",
    acceptedName: "",
    ...over,
  };
}

function letters(over: Partial<OfferLetters> = {}): OfferLetters {
  return {
    letters: [],
    canRelease: true,
    mode: "release",
    release: { eligible: true, reason: null, code: null },
    template: { name: "Standard offer", version: 1, isDraftSeed: false },
    hiringRecord: null,
    ...over,
  };
}

interface Posted {
  url: string;
  body: unknown;
}

function mockStaff(data: OfferLetters, previewWarnings: string[] = []) {
  const posts: Posted[] = [];
  server.use(
    http.get("*/api/v1/c/vdtc/applications/:id/offer-letters", () => HttpResponse.json(data)),
    http.get("*/api/v1/c/vdtc/senders/options", () =>
      HttpResponse.json({
        results: [
          { id: "snd-1", fromName: "HR Team", fromEmail: "hr@vdtc.co.in", isDefault: true },
        ],
      }),
    ),
    http.post("*/api/v1/c/vdtc/messages/summary", () =>
      HttpResponse.json({ total: 0, byType: [], alreadySent: [], sentWithin24h: [] }),
    ),
    http.get("*/api/v1/c/vdtc/applications/:id/messages", () => HttpResponse.json({ results: [] })),
    http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/preview", async ({ request }) => {
      posts.push({ url: new URL(request.url).pathname, body: await request.json() });
      const preview: LetterPreview = {
        previewId: "pre-1",
        documentId: "doc-pre",
        fileName: "preview.pdf",
        templateName: "Standard offer",
        templateVersion: 1,
        offerDate: "2026-12-04",
        warnings: previewWarnings,
      };
      return HttpResponse.json(preview, { status: 201 });
    }),
    http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/release", async ({ request }) => {
      posts.push({ url: new URL(request.url).pathname, body: await request.json() });
      return HttpResponse.json({ letter: letter(), warnings: [] }, { status: 201 });
    }),
    http.post("*/api/v1/c/vdtc/offer-letters/:id/withdraw", async ({ request }) => {
      posts.push({ url: new URL(request.url).pathname, body: await request.json() });
      return HttpResponse.json({ letter: letter({ state: "withdrawn" }) });
    }),
  );
  return posts;
}

function problem(code: string, status: number, detail: string, extra: object = {}) {
  return HttpResponse.json(
    { code, title: detail, detail, traceId: "t", ...extra },
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

// --- registration ----------------------------------------------------------------------------------

describe("registration", () => {
  it("adds the release action, the offer tab (slot 80) and the status section (order 30)", () => {
    expect(applicantActions[0]).toMatchObject({
      id: "release-offer",
      permission: "offers.release",
      sendsEmailType: "offer_letter",
    });
    expect(applicantActions[0]?.Bulk).toBeUndefined();
    expect(applicantTabs[0]).toMatchObject({ id: "offer", order: 80, permission: "offers.view" });
    expect(statusSections[0]).toMatchObject({ id: "offer", order: 30 });
  });

  it("is eligible only for an open application in Documents, and says why not", () => {
    const eligible = applicantActions[0]!.eligible;
    expect(eligible(makeRow(1, { stage: "documents" }) as never)).toBe(true);
    expect(eligible(makeRow(1, { stage: "interview" }) as never)).toMatch(/Documents stage/);
    expect(eligible(makeRow(1, { stage: "documents", isOpen: false }) as never)).toMatch(/open/);
  });
});

// --- the release dialog ----------------------------------------------------------------------------

describe("ReleaseDialog", () => {
  const row = makeRow(1, { stage: "documents" });

  async function fill(dialog: HTMLElement) {
    const user = userEvent.setup();
    await waitFor(() => expect(within(dialog).getByLabelText(/Send from/)).toHaveValue("snd-1"));
    await user.type(within(dialog).getByRole("textbox", { name: /^Joining date/ }), plus(10));
    return user;
  }

  it("previews, then releases that preview after a confirmation naming the candidate", async () => {
    const posts = mockStaff(letters());
    const done = vi.fn();
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={done} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog", { name: "Release offer letter" });
    expect(within(dialog).getByRole("button", { name: "Release letter" })).toBeDisabled();
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByTestId("viewer")).toBeInTheDocument();
    expect(posts[0]?.url).toBe("/api/v1/c/vdtc/applications/app-1/offer-letter/preview");
    expect(posts[0]?.body).toMatchObject({
      designation: "Audit Associate",
      senderId: "snd-1",
    });
    expect(within(dialog).getByText(/reference number is assigned when you release/)).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: "Release letter" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Release the offer letter" });
    expect(within(confirm).getByText("Candidate 1")).toBeInTheDocument();
    await user.click(within(confirm).getByRole("button", { name: "Release letter" }));
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(posts[1]?.body).toEqual({ previewId: "pre-1" });
  });

  function mockSignatories() {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/signatories", () =>
        HttpResponse.json({
          results: [
            { id: "sig-1", name: "Anita Rao", title: "Chief People Officer", status: "active" },
            { id: "sig-2", name: "Vikram Seth", title: "Partner", status: "active" },
          ],
          nextCursor: null,
        }),
      ),
    );
  }

  it("signed by: sends the chosen signatory, remembers it for the next letter, default sends none", async () => {
    window.localStorage.removeItem("hrms.offer.signatory.vdtc");
    const posts = mockStaff(letters());
    mockSignatories();
    const first = wrap(
      <ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />,
      HM,
    );
    let dialog = await screen.findByRole("dialog");
    const select = await within(dialog).findByLabelText(/Signed by/);
    await waitFor(() =>
      expect(within(dialog).getByRole("option", { name: /Anita Rao/ })).toBeVisible(),
    );
    expect(within(select).getAllByRole("option")[0]).toHaveTextContent("Default (sender name)");
    let user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByTestId("viewer");
    expect(posts[0]?.body).toMatchObject({ signatoryId: null });
    first.unmount();

    posts.length = 0;
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    dialog = await screen.findByRole("dialog");
    user = await fill(dialog);
    await user.selectOptions(await within(dialog).findByLabelText(/Signed by/), "sig-2");
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByTestId("viewer");
    expect(posts[0]?.body).toMatchObject({ signatoryId: "sig-2" });
    // changing who signs after the preview makes it stale
    await user.selectOptions(within(dialog).getByLabelText(/Signed by/), "sig-1");
    expect(
      await within(dialog).findByText(/You changed the details after the preview/),
    ).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Release letter" })).toBeDisabled();
    expect(window.localStorage.getItem("hrms.offer.signatory.vdtc")).toBe("sig-2");
  });

  it("signed by: the dialog has no serious or critical axe issues", async () => {
    mockStaff(letters());
    mockSignatories();
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByLabelText(/Signed by/);
    expect(await axeViolations(dialog)).toEqual([]);
  });

  it("signed by: pre-selects the last choice while that signatory is still in the list", async () => {
    window.localStorage.setItem("hrms.offer.signatory.vdtc", "sig-2");
    mockStaff(letters());
    mockSignatories();
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText(/Signed by/)).toHaveValue("sig-2"));
  });

  it("signed by: forgets a remembered signatory that is no longer active", async () => {
    window.localStorage.setItem("hrms.offer.signatory.vdtc", "sig-gone");
    mockStaff(letters());
    mockSignatories();
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText(/Signed by/)).toHaveValue(""));
  });

  it("signed by: shows a server refusal of the signatory on the field", async () => {
    mockStaff(letters());
    mockSignatories();
    server.use(
      http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/preview", () =>
        problem("VALIDATION_ERROR", 400, "Choose one of the company's signatories.", {
          fieldErrors: { signatoryId: ["Choose a signatory from the list."] },
        }),
      ),
    );
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.selectOptions(await within(dialog).findByLabelText(/Signed by/), "sig-1");
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText("Choose a signatory from the list.")).toBeVisible();
  });

  it("refuses a past joining date before calling the server", async () => {
    const posts = mockStaff(letters());
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = userEvent.setup();
    await user.type(
      within(dialog).getByRole("textbox", { name: /^Joining date/ }),
      dayjs().subtract(3, "day").format("DD-MM-YYYY"),
    );
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(
      await within(dialog).findByText(/joining date cannot be in the past/),
    ).toBeInTheDocument();
    expect(posts).toHaveLength(0);
  });

  it("changing an input after the preview makes it stale and blocks the release", async () => {
    mockStaff(letters());
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByTestId("viewer");
    await user.type(within(dialog).getByRole("textbox", { name: /^Designation/ }), " II");
    expect(await within(dialog).findByText(/Preview the letter again/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Release letter" })).toBeDisabled();
  });

  it("lists the salary lines the server found and makes no preview", async () => {
    mockStaff(letters());
    server.use(
      http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/preview", () =>
        problem("SALARY_WORDS_FOUND", 400, "The letter mentions pay.", {
          fieldErrors: { lines: ["Annual CTC of INR 9,00,000"] },
        }),
      ),
    );
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText("Annual CTC of INR 9,00,000")).toBeInTheDocument();
    expect(within(dialog).queryByTestId("viewer")).not.toBeInTheDocument();
  });

  it("blocks the release of the draft placeholder template", async () => {
    mockStaff(letters(), ["DRAFT_TEMPLATE"]);
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/still uses the draft placeholder/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Release letter" })).toBeDisabled();
  });

  it("asks twice when the job has no free opening (I08)", async () => {
    const posts = mockStaff(letters(), ["OPENINGS_EXCEEDED"]);
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByText(/as many offers out or accepted as it has openings/);
    await user.click(within(dialog).getByRole("button", { name: "Release letter" }));
    const first = await screen.findByRole("alertdialog", { name: "More offers than openings" });
    await user.click(within(first).getByRole("button", { name: "Release anyway" }));
    const second = await screen.findByRole("alertdialog", { name: "Release the offer letter" });
    await user.click(within(second).getByRole("button", { name: "Release letter" }));
    await waitFor(() => expect(posts.some((p) => p.url.endsWith("/release"))).toBe(true));
  });

  it("a stale preview answer from the server drops the preview", async () => {
    mockStaff(letters());
    server.use(
      http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/release", () =>
        problem("PREVIEW_STALE", 409, "The details changed since the preview. Preview again."),
      ),
    );
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog");
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    await within(dialog).findByTestId("viewer");
    await user.click(within(dialog).getByRole("button", { name: "Release letter" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Release the offer letter" });
    await user.click(within(confirm).getByRole("button", { name: "Release letter" }));
    expect(
      await within(dialog).findByText(/Preview again/, { selector: "div" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(within(dialog).queryByTestId("viewer")).not.toBeInTheDocument());
  });

  it("gives preview and release a long timeout and shows a progress message meanwhile", async () => {
    const posts = mockStaff(letters());
    server.use(
      http.post("*/api/v1/c/vdtc/applications/:id/offer-letter/preview", async () => {
        await delay(150);
        return HttpResponse.json(
          {
            previewId: "pre-1",
            documentId: "doc-pre",
            fileName: "preview.pdf",
            templateName: "Standard offer",
            templateVersion: 1,
            offerDate: "2026-12-04",
            warnings: [],
          } satisfies LetterPreview,
          { status: 201 },
        );
      }),
    );
    const post = vi.spyOn(api, "post");
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog", { name: "Release offer letter" });
    const user = await fill(dialog);
    expect(within(dialog).queryByText(PREPARING_MESSAGE)).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(PREPARING_MESSAGE)).toBeInTheDocument();
    await within(dialog).findByTestId("viewer");
    expect(within(dialog).queryByText(PREPARING_MESSAGE)).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Release letter" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Release the offer letter" });
    await user.click(within(confirm).getByRole("button", { name: "Release letter" }));
    await waitFor(() => expect(posts.some((p) => p.url.endsWith("/release"))).toBe(true));
    const timeouts = post.mock.calls
      .filter(([url]) => /offer-letter\/(preview|release)$/.test(String(url)))
      .map(([, , config]) => config?.timeout);
    expect(timeouts).toEqual([LETTER_REQUEST_TIMEOUT_MS, LETTER_REQUEST_TIMEOUT_MS]);
    expect(LETTER_REQUEST_TIMEOUT_MS).toBeGreaterThan(120_000);
    post.mockRestore();
  });

  it("a timeout after the long wait says the letter is still being prepared, not 'check your connection'", async () => {
    mockStaff(letters());
    const timeout = Object.assign(new Error("timeout of 180000ms exceeded"), {
      isAxiosError: true,
      code: "ECONNABORTED",
    });
    const realPost = api.post.bind(api);
    const post = vi
      .spyOn(api, "post")
      .mockImplementation((url, ...rest) =>
        url.endsWith("/offer-letter/preview") ? Promise.reject(timeout) : realPost(url, ...rest),
      );
    wrap(<ReleaseDialog company="vdtc" application={row} onDone={vi.fn()} onClose={vi.fn()} />, HM);
    const dialog = await screen.findByRole("dialog", { name: "Release offer letter" });
    const user = await fill(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText(/taking longer than expected/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/Check your connection/)).not.toBeInTheDocument();
    post.mockRestore();
  });

  it("revising needs a reason", async () => {
    mockStaff(letters({ letters: [letter()], mode: "revise" }));
    wrap(
      <ReleaseDialog
        company="vdtc"
        application={row}
        revising={letter()}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      HM,
    );
    const dialog = await screen.findByRole("dialog", { name: "Revise offer letter" });
    await userEvent.setup().click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(await within(dialog).findByText("Say why the letter is revised")).toBeInTheDocument();
  });

  it("revise offers the offer_revise list to someone who may view masters, plus Other", async () => {
    mockStaff(letters({ letters: [letter()], mode: "revise" }));
    server.use(
      http.get("*/api/v1/c/vdtc/masters/reasons", ({ request }) => {
        expect(new URL(request.url).searchParams.get("category")).toBe("offer_revise");
        return HttpResponse.json({
          results: [
            { id: "r1", label: "Joining date moved", category: "offer_revise", position: 0 },
          ],
          nextCursor: null,
        });
      }),
    );
    wrap(
      <ReleaseDialog
        company="vdtc"
        application={row}
        revising={letter()}
        onDone={vi.fn()}
        onClose={vi.fn()}
      />,
      [...HM, "masters.view"],
    );
    const dialog = await screen.findByRole("dialog", { name: "Revise offer letter" });
    const select = await within(dialog).findByRole("combobox", {
      name: /Why is the letter revised/,
    });
    await waitFor(() =>
      expect(
        within(select).getByRole("option", { name: "Joining date moved" }),
      ).toBeInTheDocument(),
    );
    await userEvent.setup().selectOptions(select, "Other (type it)");
    expect(within(dialog).getByLabelText(/^Your reason/)).toBeInTheDocument();
  });
});

// --- the staff tab ---------------------------------------------------------------------------------

describe("OfferTab", () => {
  const app = makeDetail(1, { stage: "documents" });

  it("offers the release button when eligible and says so when there is no letter yet", async () => {
    mockStaff(letters());
    wrap(<OfferTab company="vdtc" application={app} />, HM);
    expect(await screen.findByRole("button", { name: "Release offer letter" })).toBeInTheDocument();
    expect(screen.getByText("No offer letter has been released yet.")).toBeInTheDocument();
  });

  it("shows the reason when the release is not possible yet", async () => {
    mockStaff(
      letters({
        release: { eligible: false, reason: "Verify every document first.", code: "GATE_NOT_MET" },
      }),
    );
    wrap(<OfferTab company="vdtc" application={app} />, HM);
    expect(await screen.findByText("Verify every document first.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Release offer letter" })).not.toBeInTheDocument();
  });

  it("lists the letters with chips, Overdue and dates in DD-MM-YYYY, and passes axe", async () => {
    mockStaff(
      letters({
        mode: "revise",
        letters: [
          letter({ overdue: true }),
          letter({
            id: "let-0",
            referenceNo: "VDTC/OFR/2026-27/0000",
            state: "superseded",
            reviseReason: "Joining date moved",
          }),
        ],
      }),
    );
    const { container } = wrap(<OfferTab company="vdtc" application={app} />, HM);
    const list = await screen.findByRole("list", { name: "Offer letters" });
    expect(within(list).getByText("Overdue")).toBeInTheDocument();
    expect(within(list).getByText("Released, awaiting answer")).toBeInTheDocument();
    expect(within(list).getByText("Replaced by a revision")).toBeInTheDocument();
    expect(within(list).getAllByText("05-01-2027")).toHaveLength(2);
    expect(within(list).getByText("Joining date moved")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("withdraws a released letter with a reason", async () => {
    const posts = mockStaff(letters({ mode: "revise", letters: [letter()] }));
    wrap(<OfferTab company="vdtc" application={app} />, HM);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Withdraw" }));
    const dialog = await screen.findByRole("alertdialog", { name: /Withdraw offer VDTC/ });
    await user.type(within(dialog).getByRole("textbox"), "Role was filled");
    await user.click(within(dialog).getByRole("button", { name: "Withdraw offer" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({
      url: "/api/v1/c/vdtc/offer-letters/let-1/withdraw",
      body: { reason: "Role was filled" },
    });
  });

  it("withdraw offers the offer_withdraw list to someone who may view masters, and Other still types", async () => {
    const posts = mockStaff(letters({ mode: "revise", letters: [letter()] }));
    server.use(
      http.get("*/api/v1/c/vdtc/masters/reasons", ({ request }) => {
        expect(new URL(request.url).searchParams.get("category")).toBe("offer_withdraw");
        return HttpResponse.json({
          results: [
            { id: "r1", label: "Role was filled", category: "offer_withdraw", position: 0 },
            { id: "r2", label: "Budget frozen", category: "offer_withdraw", position: 1 },
          ],
          nextCursor: null,
        });
      }),
    );
    wrap(<OfferTab company="vdtc" application={app} />, [...HM, "masters.view"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Withdraw" }));
    const dialog = await screen.findByRole("alertdialog", { name: /Withdraw offer VDTC/ });
    const select = await within(dialog).findByRole("combobox", { name: /^Reason/ });
    await waitFor(() => expect(within(select).getByRole("option", { name: "Budget frozen" })));
    await user.selectOptions(select, "Budget frozen");
    await user.click(within(dialog).getByRole("button", { name: "Withdraw offer" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ body: { reason: "Budget frozen" } });
  });

  it("someone without masters.view never asks for the reason list and gets a plain text box", async () => {
    const asked: string[] = [];
    mockStaff(letters({ mode: "revise", letters: [letter()] }));
    server.use(
      http.get("*/api/v1/c/vdtc/masters/reasons", ({ request }) => {
        asked.push(request.url);
        return HttpResponse.json({ results: [], nextCursor: null });
      }),
    );
    wrap(<OfferTab company="vdtc" application={app} />, HM);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Withdraw" }));
    const dialog = await screen.findByRole("alertdialog", { name: /Withdraw offer VDTC/ });
    expect(within(dialog).getByRole("textbox")).toBeInTheDocument();
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(asked).toEqual([]);
  });

  it("hides Revise and Withdraw from someone without offers.release", async () => {
    mockStaff(letters({ mode: null, canRelease: false, letters: [letter()] }));
    wrap(<OfferTab company="vdtc" application={app} />, ["offers.view"]);
    await screen.findByRole("list", { name: "Offer letters" });
    expect(screen.queryByRole("button", { name: "Revise" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Withdraw" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hiring record" })).not.toBeInTheDocument();
  });

  it("shows the Hiring record button only when the server says it is available", async () => {
    mockStaff(
      letters({
        mode: null,
        letters: [letter({ state: "accepted" })],
        hiringRecord: {
          available: true,
          documentId: "doc-rec",
          generatedAt: "2026-12-05T05:00:00Z",
        },
      }),
    );
    wrap(<OfferTab company="vdtc" application={makeDetail(1, { stage: "hired" })} />, HR);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Hiring record" }));
    expect(await screen.findByText("Hiring record of Candidate 1")).toBeInTheDocument();
  });

  it("says the hiring record is being made until it exists", async () => {
    mockStaff(
      letters({
        mode: null,
        letters: [letter({ state: "accepted" })],
        hiringRecord: { available: false },
      }),
    );
    wrap(<OfferTab company="vdtc" application={makeDetail(1, { stage: "hired" })} />, HR);
    expect(await screen.findByText("The hiring record is being made.")).toBeInTheDocument();
  });
});

// --- the candidate's status section ----------------------------------------------------------------

function section(over: Partial<OfferSection> = {}): OfferSection {
  return {
    state: "released",
    referenceNo: "VDTC/OFR/2026-27/0001",
    designation: "Audit Associate",
    joiningDate: "2027-01-05",
    acceptBy: "2026-12-12",
    overdue: false,
    documentPath: "offer/pdf",
    canRespond: true,
    ...over,
  };
}

const PUBLIC_BASE = "*/api/v1/public/applications/tok123/offer";

function renderSection(data: OfferSection, refresh = vi.fn()) {
  const result = renderWithProviders(
    <OfferStatusSection token="tok123" data={data} refresh={refresh} />,
  );
  return { ...result, refresh };
}

describe("OfferStatusSection", () => {
  it("shows the letter details in long dates, an Accept and a Decline, and passes axe", async () => {
    const { container } = renderSection(section());
    expect(screen.getByRole("heading", { name: "Your offer letter" })).toBeInTheDocument();
    expect(screen.getByText("Waiting for your answer")).toBeInTheDocument();
    expect(screen.getByText("Audit Associate")).toBeInTheDocument();
    expect(screen.getByTestId("viewer")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept offer" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Decline" })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("will not send until the box is ticked and the name typed", async () => {
    let posted = 0;
    server.use(
      http.post(`${PUBLIC_BASE}/accept`, () => {
        posted += 1;
        return HttpResponse.json(section({ state: "accepted", canRespond: false }));
      }),
    );
    renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByText("Tick the box to accept the offer")).toBeInTheDocument();
    expect(screen.getByText("Type your full name", { selector: "p" })).toBeInTheDocument();
    expect(posted).toBe(0);
    await user.click(screen.getByRole("checkbox", { name: "I accept this offer" }));
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByText("Type your full name", { selector: "p" })).toBeInTheDocument();
    expect(posted).toBe(0);
  });

  it("explains a 409 COMPANY_INACTIVE on accept and asks the page to reload", async () => {
    server.use(
      http.post(`${PUBLIC_BASE}/accept`, () =>
        HttpResponse.json(
          { code: "COMPANY_INACTIVE", title: "Conflict", detail: "Server wording", traceId: "t" },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    const { refresh } = renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("checkbox", { name: "I accept this offer" }));
    await user.type(screen.getByRole("textbox", { name: /Type your full name/ }), "Asha Rao");
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByText("This company is no longer accepting changes through this page.")).toBeInTheDocument();
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("accepts with the typed name and then shows the thank-you without the buttons", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post(`${PUBLIC_BASE}/accept`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(section({ state: "accepted", canRespond: false }));
      }),
    );
    const { refresh } = renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("checkbox", { name: "I accept this offer" }));
    await user.type(screen.getByRole("textbox", { name: /Type your full name/ }), "  Asha Rao ");
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByText(/Thank you for accepting/)).toBeInTheDocument();
    expect(bodies).toEqual([{ accept: true, fullName: "Asha Rao" }]);
    expect(refresh).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Accept offer" })).not.toBeInTheDocument();
  });

  it("puts a wrong-name answer from the server on the name field", async () => {
    server.use(
      http.post(`${PUBLIC_BASE}/accept`, () =>
        problem("VALIDATION_ERROR", 400, "Check the highlighted fields.", {
          fieldErrors: { fullName: ["The name does not match your application."] },
        }),
      ),
    );
    renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("checkbox", { name: "I accept this offer" }));
    await user.type(screen.getByRole("textbox", { name: /Type your full name/ }), "Someone Else");
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    expect(
      await screen.findByText("The name does not match your application."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept offer" })).toBeInTheDocument();
  });

  it("declines with an optional reason through a confirming dialog", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post(`${PUBLIC_BASE}/decline`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(section({ state: "declined", canRespond: false }));
      }),
    );
    renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Decline" }));
    const dialog = await screen.findByRole("dialog", { name: "Decline this offer" });
    await user.type(within(dialog).getByRole("textbox"), "Accepted another job");
    await user.click(within(dialog).getByRole("button", { name: "Decline offer" }));
    expect(await screen.findByText(/You declined this offer/)).toBeInTheDocument();
    expect(bodies).toEqual([{ reason: "Accepted another job" }]);
  });

  it("decline offers the company's list and still allows Other", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post(`${PUBLIC_BASE}/decline`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(section({ state: "declined", canRespond: false }));
      }),
    );
    renderWithProviders(
      <OfferStatusSection
        token="tok123"
        data={section()}
        refresh={vi.fn()}
        reasonOptions={["Salary too low", "Better offer"]}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Decline" }));
    const dialog = await screen.findByRole("dialog", { name: "Decline this offer" });
    await user.selectOptions(within(dialog).getByRole("combobox"), "Other (type it)");
    await user.type(within(dialog).getByRole("textbox"), "Family reasons");
    await user.click(within(dialog).getByRole("button", { name: "Decline offer" }));
    expect(await screen.findByText(/You declined this offer/)).toBeInTheDocument();
    expect(bodies).toEqual([{ reason: "Family reasons" }]);
  });

  it("a withdrawn letter shows a note and no letter or buttons", () => {
    renderSection(section({ state: "withdrawn", canRespond: false, documentPath: null }));
    expect(screen.getByText(/This offer has been withdrawn/)).toBeInTheDocument();
    expect(screen.queryByTestId("viewer")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept offer" })).not.toBeInTheDocument();
  });

  it("keeps the buttons past the accept-by date and shows no Overdue to the candidate (I05)", () => {
    renderSection(section({ acceptBy: "2020-01-01", overdue: false }));
    expect(screen.getByRole("button", { name: "Accept offer" })).toBeEnabled();
    expect(screen.queryByText("Overdue")).not.toBeInTheDocument();
  });

  it("refreshes the page when the offer is no longer open", async () => {
    server.use(
      http.post(`${PUBLIC_BASE}/decline`, () =>
        problem("OFFER_NOT_OPEN", 409, "This offer is no longer open."),
      ),
    );
    const { refresh } = renderSection(section());
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Decline" }));
    const dialog = await screen.findByRole("dialog", { name: "Decline this offer" });
    await user.click(within(dialog).getByRole("button", { name: "Decline offer" }));
    expect(await within(dialog).findByText("This offer is no longer open.")).toBeInTheDocument();
    expect(refresh).toHaveBeenCalled();
  });
});
