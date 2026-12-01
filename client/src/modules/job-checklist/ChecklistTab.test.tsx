import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { JobChecklist } from "@/api/hooks/checklists";
import type { JobBuilderSectionProps } from "@/app/registry-types";
import { emptyChecklistSchema } from "@/form-engine/builder";
import type { FormSchema } from "@/form-engine/schema";
import { makeCompany, makeMe } from "@/test/fixtures";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";
import { ChecklistTab, ChecklistTabPreview } from "./ChecklistTab";
import { jobBuilderSections } from "./jobBuilderSections";

vi.setConfig({ testTimeout: 40_000 });

const URL_CHECKLIST = "*/api/v1/c/vdtc/jobs/j1/document-checklist";

const withPan: FormSchema = {
  schemaVersion: 1,
  kind: "checklist",
  settings: { layout: "single" },
  sections: [
    {
      id: "sidentity1",
      title: "Identity",
      items: [
        {
          id: "qpan000001",
          type: "file",
          label: "PAN card",
          required: true,
          pii: "pii",
          validation: { accept: ["pdf"], maxSizeMb: 5, maxFiles: 1 },
        },
      ],
    },
  ],
};

function checklistOf(over: Partial<JobChecklist> = {}): JobChecklist {
  return {
    jobId: "j1",
    schema: emptyChecklistSchema(),
    versionNo: null,
    updatedAt: null,
    itemCount: 0,
    problems: [],
    hasRequests: false,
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

function mount(ui: React.ReactElement) {
  const me = makeMe({ companies: [makeCompany({ permissions: ["checklists.manage"] })] });
  return renderWithProviders(ui, { me, route: "/c/vdtc/jobs/j1", path: "/c/:company/jobs/:id" });
}

function serve(initial: JobChecklist) {
  const puts: Array<{ schema: FormSchema; expectedUpdatedAt: string | null }> = [];
  server.use(
    http.get(URL_CHECKLIST, () => HttpResponse.json(initial)),
    http.put(URL_CHECKLIST, async ({ request }) => {
      const body = (await request.json()) as (typeof puts)[number];
      puts.push(body);
      return HttpResponse.json(
        checklistOf({
          schema: body.schema,
          versionNo: 1,
          updatedAt: "2026-12-01T10:00:01.000Z",
          itemCount: body.schema.sections.reduce((n, s) => n + s.items.length, 0),
        }),
      );
    }),
  );
  return puts;
}

describe("registry entry", () => {
  it("is tab 5 with a Preview, gated by checklists.manage", () => {
    expect(jobBuilderSections).toHaveLength(1);
    expect(jobBuilderSections[0]).toMatchObject({
      tab: "documents",
      permission: "checklists.manage",
      title: "Documents",
      Preview: ChecklistTabPreview,
    });
  });
});

describe("ChecklistTab", () => {
  it("says the checklist needs an item when it is empty", async () => {
    serve(checklistOf());
    mount(<ChecklistTab {...props()} />);
    expect(await screen.findByText(/at least one item/i)).toBeInTheDocument();
  });

  it("autosaves one PUT for a burst, with a null version before the first save", async () => {
    const puts = serve(checklistOf());
    mount(<ChecklistTab {...props()} />);
    const user = userEvent.setup({ delay: null });
    await screen.findByRole("heading", { name: "Documents" });
    const add = screen.getByRole("button", { name: /^add (upload )?section$/i });
    await user.click(add);
    await user.click(add);
    await waitFor(() => expect(puts).toHaveLength(1), { timeout: 8000 });
    await new Promise((r) => setTimeout(r, 1600));
    expect(puts).toHaveLength(1);
    expect(puts[0]?.expectedUpdatedAt).toBeNull();
    expect(puts[0]?.schema.kind).toBe("checklist");
    expect(puts[0]?.schema.sections).toHaveLength(2);
  });

  it("explains that changes become versions once requests were sent", async () => {
    serve(
      checklistOf({
        schema: withPan,
        versionNo: 2,
        updatedAt: "2026-12-01T09:00:00.000Z",
        itemCount: 1,
        hasRequests: true,
      }),
    );
    mount(<ChecklistTab {...props()} />);
    expect(await screen.findByText(/each change becomes a new version/i)).toBeInTheDocument();
    expect(screen.getByText(/Checklist version 2/)).toBeInTheDocument();
  });
});

describe("ChecklistTabPreview", () => {
  it("shows every item as Waiting", async () => {
    serve(
      checklistOf({
        schema: withPan,
        versionNo: 1,
        updatedAt: "2026-12-01T09:00:00.000Z",
        itemCount: 1,
      }),
    );
    mount(<ChecklistTabPreview {...props()} />);
    const preview = await screen.findByRole("region", { name: "Document checklist preview" });
    expect(await within(preview).findByText("PAN card")).toBeInTheDocument();
    expect(within(preview).getByText("Waiting")).toBeInTheDocument();
  });

  it("follows edits made in the tab before they are saved", async () => {
    serve(
      checklistOf({
        schema: withPan,
        versionNo: 1,
        updatedAt: "2026-12-01T09:00:00.000Z",
        itemCount: 1,
      }),
    );
    mount(
      <>
        <ChecklistTab {...props()} />
        <ChecklistTabPreview {...props()} />
      </>,
    );
    const preview = await screen.findByRole("region", { name: "Document checklist preview" });
    const user = userEvent.setup({ delay: null });
    await screen.findByRole("heading", { name: "Documents" });
    expect(within(preview).queryByText("Aadhaar")).not.toBeInTheDocument();
    const title = await screen.findByDisplayValue("Identity");
    const section = title.closest("section");
    const addItem = Array.from(section?.querySelectorAll("button") ?? []).find((b) =>
      /^add (question|item)$/i.test(b.textContent ?? ""),
    );
    if (!addItem) throw new Error("add item button not found");
    await user.click(addItem);
    const label = await screen.findByRole("textbox", { name: /^(Question|Item|Document)/ });
    await user.click(label);
    await user.type(label, "Aadhaar");
    await waitFor(() => expect(within(preview).getByText("Aadhaar")).toBeInTheDocument(), {
      timeout: 8000,
    });
  });
});
