import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { FormDraft } from "@/api/hooks/forms";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { defaultApplicationSchema } from "@/form-engine/builder";
import type { FormSchema } from "@/form-engine/schema";
import { makeCompany, makeMe } from "@/test/fixtures";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { FormTab } from "./FormTab";

const toast = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
  info: vi.fn(),
  message: vi.fn(),
}));
vi.mock("sonner", () => ({ toast }));

vi.setConfig({ testTimeout: 40_000 });

const URL_DRAFT = "*/api/v1/c/vdtc/jobs/j1/form/draft";
const URL_PUBLISH = "*/api/v1/c/vdtc/jobs/j1/form/publish";
const T0 = "2026-12-01T10:00:00.000Z";

function draftOf(over: Partial<FormDraft> = {}): FormDraft {
  return {
    jobId: "j1",
    schema: defaultApplicationSchema(),
    updatedAt: T0,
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

const props: JobBuilderSectionProps = {
  company: "vdtc",
  jobId: "j1",
  job: { id: "j1" },
  readOnly: false,
  onDirtyChange: vi.fn(),
};

function mountTab() {
  const me = makeMe({
    companies: [makeCompany({ permissions: ["forms.edit", "forms.templates.manage"] })],
  });
  return renderWithProviders(<FormTab {...props} />, {
    me,
    route: "/c/vdtc/jobs/j1",
    path: "/c/:company/jobs/:id",
  });
}

type Put = { schema: FormSchema; expectedUpdatedAt: string | null };

beforeEach(() => {
  Object.values(toast).forEach((fn) => fn.mockClear());
});

describe("publish after a save that did not succeed (review H1)", () => {
  async function editAndWaitUntilPending(user: ReturnType<typeof userEvent.setup>) {
    await screen.findByRole("heading", { name: "Application form" });
    await user.click(screen.getByRole("button", { name: /^add section$/i }));
    await screen.findByText("Unsaved changes"); // the builder emitted and autosave holds it
  }

  it("does not publish when the save it triggers is a stale write", async () => {
    let posts = 0;
    server.use(
      http.get(URL_DRAFT, () => HttpResponse.json(draftOf())),
      http.put(URL_DRAFT, () => problem(409, "STALE_WRITE", "Changed elsewhere.")),
      http.post(URL_PUBLISH, () => {
        posts += 1;
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await editAndWaitUntilPending(user);
    await user.click(screen.getByRole("button", { name: /publish version 1/i }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/changed by someone else/i)),
    );
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(posts).toBe(0);
  });

  it("does not publish when the save it triggers fails", async () => {
    let posts = 0;
    server.use(
      http.get(URL_DRAFT, () => HttpResponse.json(draftOf())),
      http.put(URL_DRAFT, () => problem(400, "VALIDATION_ERROR", "The form has problems.")),
      http.post(URL_PUBLISH, () => {
        posts += 1;
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await editAndWaitUntilPending(user);
    await user.click(screen.getByRole("button", { name: /publish version 1/i }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/could not be saved/i)),
    );
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(posts).toBe(0);
  });

  it("uses the problems and version number of the save it just made", async () => {
    server.use(
      http.get(URL_DRAFT, () => HttpResponse.json(draftOf())),
      http.put(URL_DRAFT, async ({ request }) => {
        const body = (await request.json()) as Put;
        return HttpResponse.json(
          draftOf({
            schema: body.schema,
            updatedAt: "2026-12-01T10:00:05.000Z",
            nextVersionNo: 4,
            problems: [{ path: "sections[1].title", code: "structure", message: "Add a title." }],
          }),
        );
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await editAndWaitUntilPending(user);
    await user.click(screen.getByRole("button", { name: /publish version 1/i }));
    // the save came back with a problem, so the confirm never opens
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Fix the problems in the form before publishing it.",
      ),
    );
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});

describe("autosave after a publish (review M2)", () => {
  it("sends the draft's new timestamp, not the one from before the publish", async () => {
    const T1 = "2026-12-01T10:00:09.000Z";
    let reads = 0;
    const puts: Put[] = [];
    server.use(
      http.get(URL_DRAFT, () => {
        reads += 1;
        return HttpResponse.json(
          reads === 1
            ? draftOf()
            : draftOf({
                updatedAt: T1,
                unpublishedChanges: false,
                latestVersion: { versionNo: 1, publishedAt: T1, used: false },
                nextVersionNo: 2,
              }),
        );
      }),
      http.post(URL_PUBLISH, () =>
        HttpResponse.json(
          { versionNo: 1, publishedAt: T1, used: false, reReview: false, jobState: "draft" },
          { status: 201 },
        ),
      ),
      http.put(URL_DRAFT, async ({ request }) => {
        const body = (await request.json()) as Put;
        puts.push(body);
        return HttpResponse.json(
          draftOf({ schema: body.schema, updatedAt: "2026-12-01T10:00:20.000Z" }),
        );
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await user.click(await screen.findByRole("button", { name: /publish version 1/i }));
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: /^publish$/i }),
    );
    await screen.findByText(/Published version 1\./);
    await user.click(screen.getByRole("button", { name: /^add section$/i }));
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 8000 });
    expect(puts[0]?.expectedUpdatedAt).toBe(T1);
    expect(screen.queryByText("Out of date")).not.toBeInTheDocument();
  });
});

describe("edits made while a save is in flight (review M1)", () => {
  it("are not replaced by the server's tidied copy", async () => {
    const puts: Put[] = [];
    let release: () => void = () => undefined;
    const held = new Promise<void>((r) => (release = r));
    let firstSeen: () => void = () => undefined;
    const first = new Promise<void>((r) => (firstSeen = r));
    server.use(
      http.get(URL_DRAFT, () => HttpResponse.json(draftOf())),
      http.put(URL_DRAFT, async ({ request }) => {
        const body = (await request.json()) as Put;
        puts.push(body);
        if (puts.length === 1) {
          firstSeen();
          await held;
        }
        // the server tidies the declaration wording in every answer
        const tidied = structuredClone(body.schema);
        const declaration = tidied.sections[0]?.items.find((q) => q.system === "declaration");
        if (declaration) declaration.label = "Company wording.";
        return HttpResponse.json(
          draftOf({ schema: tidied, updatedAt: `2026-12-01T10:00:0${puts.length}.000Z` }),
        );
      }),
    );
    mountTab();
    const user = userEvent.setup({ delay: null });
    await screen.findByRole("heading", { name: "Application form" });
    const add = screen.getByRole("button", { name: /^add section$/i });
    await user.click(add);
    await first; // save 1 is in flight
    await user.click(add); // a second edit while it is
    await screen.findByText("Unsaved changes").catch(() => undefined);
    await new Promise((r) => setTimeout(r, 600)); // let the builder hand the edit to autosave
    release();
    await waitFor(() => expect(puts).toHaveLength(2), { timeout: 10_000 });
    expect(puts[0]?.schema.sections).toHaveLength(2);
    expect(puts[1]?.schema.sections).toHaveLength(3); // the second edit was kept and sent
    await waitFor(() =>
      expect(screen.getAllByRole("textbox", { name: /section title/i })).toHaveLength(2),
    );
  });
});
