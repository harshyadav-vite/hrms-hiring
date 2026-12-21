import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { parseQuestionFile, type FormDraft } from "@/api/hooks/forms";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { defaultApplicationSchema } from "@/form-engine/builder";
import { addQuestion, addSectionWithTitle, type Harness } from "@/form-engine/builder/testkit";
import type { FormSchema } from "@/form-engine/schema";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { FormTab, FormTabPreview } from "./FormTab";
import { jobBuilderSections } from "./jobBuilderSections";

vi.setConfig({ testTimeout: 40_000 });

const URL_DRAFT = "*/api/v1/c/vdtc/jobs/j1/form/draft";
const URL_PUBLISH = "*/api/v1/c/vdtc/jobs/j1/form/publish";

function draftOf(over: Partial<FormDraft> = {}): FormDraft {
  return {
    jobId: "j1",
    schema: defaultApplicationSchema(),
    updatedAt: "2026-12-01T10:00:00.000Z",
    problems: [],
    latestVersion: null,
    nextVersionNo: 1,
    unpublishedChanges: true,
    jobState: "draft",
    requiresReReview: false,
    notices: [],
    ...over,
  };
}

const props = (over: Partial<JobBuilderSectionProps> = {}): JobBuilderSectionProps => ({
  company: "vdtc",
  jobId: "j1",
  job: { id: "j1" },
  readOnly: false,
  onDirtyChange: vi.fn(),
  ...over,
});

const me = () =>
  makeMe({
    companies: [makeCompany({ permissions: ["forms.edit", "forms.templates.manage"] })],
  });

function mountTab(ui = <FormTab {...props()} />) {
  return renderWithProviders(ui, {
    me: me(),
    route: "/c/vdtc/jobs/j1",
    path: "/c/:company/jobs/:id",
  });
}

/** Serves the draft and records every PUT; each save moves `updatedAt` on. */
function serve(initial: FormDraft = draftOf()) {
  const puts: Array<{ schema: FormSchema; expectedUpdatedAt: string | null }> = [];
  let version = 0;
  server.use(
    http.get(URL_DRAFT, () => HttpResponse.json(initial)),
    http.put(URL_DRAFT, async ({ request }) => {
      const body = (await request.json()) as (typeof puts)[number];
      puts.push(body);
      version += 1;
      return HttpResponse.json(
        draftOf({ schema: body.schema, updatedAt: `2026-12-01T10:00:0${version}.000Z` }),
      );
    }),
  );
  return puts;
}

const harness = (): Harness => ({ user: userEvent.setup({ delay: null }) }) as unknown as Harness;

describe("registry entry", () => {
  it("is tab 2 with a Preview, gated by forms.edit", () => {
    expect(jobBuilderSections).toHaveLength(1);
    const [entry] = jobBuilderSections;
    expect(entry).toMatchObject({
      tab: "form",
      permission: "forms.edit",
      title: "Application form",
    });
    expect(entry?.Preview).toBe(FormTabPreview);
  });
});

describe("FormTab autosave", () => {
  it("sends one PUT for a burst of edits, carrying the version it loaded", async () => {
    const puts = serve();
    mountTab();
    const user = userEvent.setup({ delay: null });
    await screen.findByRole("heading", { name: "Application form" });
    const add = screen.getByRole("button", { name: /^add section$/i });
    await user.click(add);
    await user.click(add);
    await user.click(add);
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 8000 });
    await new Promise((r) => setTimeout(r, 1600)); // nothing more follows a finished burst
    expect(puts).toHaveLength(1);
    expect(puts[0]?.expectedUpdatedAt).toBe("2026-12-01T10:00:00.000Z");
    expect(puts[0]?.schema.sections).toHaveLength(4); // the locked block and three new sections
    expect(await screen.findByText("All changes saved")).toBeInTheDocument();
  });

  it("uses the version of the last save for the next one", async () => {
    const puts = serve();
    mountTab();
    const user = userEvent.setup({ delay: null });
    await screen.findByRole("heading", { name: "Application form" });
    await user.click(screen.getByRole("button", { name: /^add section$/i }));
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 8000 });
    await screen.findByText("All changes saved");
    await user.click(screen.getByRole("button", { name: /^add section$/i }));
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 8000 });
    expect(puts[1]?.expectedUpdatedAt).toBe("2026-12-01T10:00:01.000Z");
  });

  it("shows a stale write as an alert and sends nothing more", async () => {
    let calls = 0;
    server.use(
      http.get(URL_DRAFT, () => HttpResponse.json(draftOf())),
      http.put(URL_DRAFT, () => {
        calls += 1;
        return problem(409, "STALE_WRITE", "This record was changed by someone else.");
      }),
    );
    mountTab();
    const h = harness();
    await screen.findByRole("heading", { name: "Application form" });
    await addSectionWithTitle(h, "Mine");
    expect(
      await screen.findByText(/changed by someone else while you were editing/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
    expect(screen.getByText("Out of date")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1500));
    expect(calls).toBe(1);
  });

  it("tells the host when there are unsaved changes", async () => {
    serve();
    const onDirtyChange = vi.fn();
    mountTab(<FormTab {...props({ onDirtyChange })} />);
    const h = harness();
    await screen.findByRole("heading", { name: "Application form" });
    await addSectionWithTitle(h, "Dirty");
    await waitFor(() => expect(onDirtyChange).toHaveBeenCalledWith(true), { timeout: 8000 });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false), { timeout: 8000 });
  });
});

describe("FormTab publish", () => {
  const latest = { versionNo: 1, publishedAt: "2026-11-30T10:00:00Z", used: true };

  it("asks 'Publish form version n+1?' and does nothing on cancel", async () => {
    serve(draftOf({ latestVersion: latest, nextVersionNo: 2 }));
    let posts = 0;
    server.use(
      http.post(URL_PUBLISH, () => {
        posts += 1;
        return HttpResponse.json(
          { ...latest, versionNo: 2, used: false, reReview: false, jobState: "draft" },
          { status: 201 },
        );
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await user.click(await screen.findByRole("button", { name: /publish version 2/i }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Publish form version 2?")).toBeInTheDocument();
    expect(within(dialog).getByText("Approved posts go back to review.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /cancel/i }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(posts).toBe(0);
  });

  it("publishes after the confirm and refreshes the version line", async () => {
    let reads = 0;
    let posts = 0;
    server.use(
      http.get(URL_DRAFT, () => {
        reads += 1;
        return HttpResponse.json(
          reads === 1
            ? draftOf({ latestVersion: latest, nextVersionNo: 2 })
            : draftOf({
                latestVersion: { ...latest, versionNo: 2, used: false },
                nextVersionNo: 3,
                unpublishedChanges: false,
              }),
        );
      }),
      http.post(URL_PUBLISH, () => {
        posts += 1;
        return HttpResponse.json(
          {
            versionNo: 2,
            publishedAt: "2026-12-01T10:00:00Z",
            used: false,
            reReview: true,
            jobState: "in_review",
          },
          { status: 201 },
        );
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await user.click(await screen.findByRole("button", { name: /publish version 2/i }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: /^publish$/i }),
    );
    await waitFor(() => expect(posts).toBe(1));
    expect(await screen.findByText(/Published version 2\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /publish version 3/i })).toBeDisabled(); // nothing new to publish
  });

  it("does not offer to publish what is already published", async () => {
    serve(draftOf({ latestVersion: latest, nextVersionNo: 2, unpublishedChanges: false }));
    mountTab();
    expect(await screen.findByRole("button", { name: /publish version 2/i })).toBeDisabled();
  });

  it("warns that a live post goes back to review", async () => {
    serve(
      draftOf({
        jobState: "published",
        requiresReReview: true,
        latestVersion: latest,
        nextVersionNo: 2,
      }),
    );
    mountTab();
    expect(await screen.findByText(/sends it back to review/i)).toBeInTheDocument();
  });

  it("refuses to publish while the server still lists problems", async () => {
    let posts = 0;
    serve(
      draftOf({
        problems: [
          { path: "sections[1].items[0].label", code: "structure", message: "Write the question." },
        ],
      }),
    );
    server.use(
      http.post(URL_PUBLISH, () => {
        posts += 1;
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await user.click(await screen.findByRole("button", { name: /publish version 1/i }));
    expect(
      screen.queryByRole("alertdialog", { name: /publish form version/i }),
    ).not.toBeInTheDocument();
    expect(posts).toBe(0);
  });

  it("hides editing and publishing for a read-only viewer", async () => {
    serve();
    mountTab(<FormTab {...props({ readOnly: true })} />);
    await screen.findByRole("heading", { name: "Application form" });
    expect(screen.queryByRole("button", { name: /publish version/i })).not.toBeInTheDocument();
    expect(screen.getByText("Read only")).toBeInTheDocument();
  });
});

describe("FormTab Fill from a list", () => {
  async function openDropdown(permissions: string[]) {
    serve();
    renderWithProviders(<FormTab {...props()} />, {
      me: makeMe({ companies: [makeCompany({ permissions })] }),
      route: "/c/vdtc/jobs/j1",
      path: "/c/:company/jobs/:id",
    });
    const h = harness();
    await screen.findByRole("heading", { name: "Application form" });
    await addSectionWithTitle(h, "Extra");
    await addQuestion(h, "Extra", "dropdown", "Notice period");
    await screen.findByRole("textbox", { name: "Option 1" }); // the options editor is on screen
  }

  it("is hidden without masters.view", async () => {
    await openDropdown(["forms.edit"]);
    expect(screen.queryByRole("button", { name: "Fill from a list" })).not.toBeInTheDocument();
  });

  it("is offered with masters.view", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists", () =>
        HttpResponse.json({ results: [], nextCursor: null }),
      ),
    );
    await openDropdown(["forms.edit", "masters.view"]);
    expect(await screen.findByRole("button", { name: "Fill from a list" })).toBeInTheDocument();
  });
});

describe("FormTabPreview", () => {
  it("shows the candidate view and follows edits before they are saved", async () => {
    serve();
    mountTab(
      <>
        <FormTab {...props()} />
        <FormTabPreview {...props()} />
      </>,
    );
    const preview = await screen.findByRole("region", { name: "Application form preview" });
    expect(within(preview).getByText("Resume")).toBeInTheDocument();
    expect(within(preview).queryByText("Notice period")).not.toBeInTheDocument();
    const h = harness();
    await screen.findByRole("heading", { name: "Application form" });
    await addSectionWithTitle(h, "Extra");
    await addQuestion(h, "Extra", "short_text", "Notice period");
    await waitFor(() => expect(within(preview).getByText("Notice period")).toBeInTheDocument(), {
      timeout: 8000,
    });
  });

  it("switches between mobile and desktop width", async () => {
    serve();
    mountTab(<FormTabPreview {...props()} />);
    const frame = await screen.findByTestId("preview-frame");
    expect(frame).toHaveAttribute("data-device", "desktop");
    await userEvent
      .setup({ delay: null })
      .click(screen.getByRole("button", { name: "Mobile width" }));
    expect(frame).toHaveAttribute("data-device", "mobile");
    expect(frame.style.maxWidth).toBe("390px");
  });
});

describe("question import", () => {
  it("posts the file and the kind to the parse endpoint and returns the sections", async () => {
    let contentType = "";
    let text = "";
    server.use(
      http.post("*/api/v1/c/vdtc/form-imports/parse", async ({ request }) => {
        contentType = request.headers.get("content-type") ?? "";
        text = await request.text();
        return HttpResponse.json({
          kind: "checklist",
          sections: [],
          rows: [],
          imported: 0,
          skipped: 0,
        });
      }),
    );
    const result = await parseQuestionFile("vdtc", new File(["x"], "q.xlsx"), "checklist");
    expect(contentType).toMatch(/^multipart\/form-data/);
    expect(text).toContain('filename="q.xlsx"');
    expect(text).toMatch(/name="kind"\s+checklist/);
    expect(result.sections).toEqual([]);
  });
});
