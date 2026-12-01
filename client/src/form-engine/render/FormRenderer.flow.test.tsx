import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, useState } from "react";
import { vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import type { AnswerMap, FileRef, FormSchema } from "../schema";
import { FormRenderer, type FormRendererHandle, type FormRendererProps } from "./FormRenderer";
import { RESUME, YN, harness, q, schemaWith, setup } from "./testUtils";

vi.setConfig({ testTimeout: 30000 });

const user = () => userEvent.setup({ delay: null });

const STEP1: AnswerMap = {
  qresume: RESUME,
  qfullname: "Asha Rao",
  qemail: "asha@example.com",
  qphone: "9876543210",
};

function stepperSchema(): FormSchema {
  const s = schemaWith(
    [q({ id: "qwhy00001", type: "paragraph", label: "Why this job", required: true })],
    { settings: { layout: "stepper" } },
  );
  s.sections.push({
    id: "sthird001",
    title: "References",
    conditions: { all: [{ questionId: "qwhy00001", op: "contains", value: "ref" }] },
    items: [q({ id: "qrefer001", type: "short_text", label: "Referee name" })],
  });
  return s;
}

describe("FormRenderer: stepper", () => {
  it("shows one section per step with a progress bar, Back disabled on the first", async () => {
    const { container } = setup({ schema: stepperSchema(), initial: STEP1 });
    expect(
      screen.getByRole("progressbar", { name: /Step 1 of 2: Your details/ }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^Full name/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Why this job/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
    expect(screen.queryByRole("checkbox", { name: /I declare/ })).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("Next is blocked by an error on the step: summary shown, first invalid focused, no onSubmitStep", async () => {
    const u = user();
    const onSubmitStep = vi.fn();
    setup({ schema: stepperSchema(), initial: { qresume: RESUME }, onSubmitStep });
    await u.click(screen.getByRole("button", { name: "Next" }));
    expect(onSubmitStep).not.toHaveBeenCalled();
    expect(screen.getByRole("progressbar", { name: /Step 1 of 2/ })).toBeInTheDocument();
    const alert = await screen.findByRole("alert");
    expect(
      within(alert).getByRole("link", { name: /Full name: This field is required/ }),
    ).toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(/^Full name/)));
    await u.click(within(alert).getByRole("link", { name: /Phone number/ }));
    expect(document.activeElement).toBe(screen.getByLabelText(/^Phone number/));
  });

  it("a valid step calls onSubmitStep, moves on and puts focus on the new step heading", async () => {
    const u = user();
    const onSubmitStep = vi.fn();
    setup({ schema: stepperSchema(), initial: STEP1, onSubmitStep });
    await u.click(screen.getByRole("button", { name: "Next" }));
    expect(onSubmitStep).toHaveBeenCalledWith(0);
    const heading = await screen.findByRole("heading", { name: "More about you" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(
      screen.getByRole("progressbar", { name: /Step 2 of 2: More about you/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /I declare/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review and submit" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByLabelText(/^Full name/)).toHaveValue("Asha Rao");
  });

  it("the last step needs the required answer and the ticked declaration", async () => {
    const u = user();
    const onSubmitStep = vi.fn();
    setup({ schema: stepperSchema(), initial: { ...STEP1, qwhy00001: "Because" }, onSubmitStep });
    await u.click(screen.getByRole("button", { name: "Next" }));
    await u.click(await screen.findByRole("button", { name: "Review and submit" }));
    expect(onSubmitStep).toHaveBeenCalledTimes(1); // step 0 only
    expect(await screen.findByRole("link", { name: /Tick the declaration/ })).toBeInTheDocument();
    await u.click(screen.getByRole("checkbox", { name: /I declare/ }));
    await u.click(screen.getByRole("button", { name: "Review and submit" }));
    expect(onSubmitStep).toHaveBeenLastCalledWith(1);
  });

  it("Enter in a text box acts as Next", async () => {
    const u = user();
    const onSubmitStep = vi.fn();
    setup({ schema: stepperSchema(), initial: STEP1, onSubmitStep });
    await u.type(screen.getByLabelText(/^Full name/), " Jr{Enter}");
    expect(onSubmitStep).toHaveBeenCalledWith(0);
  });

  it("a section hidden by a condition is not a step; showing it adds one", async () => {
    const u = user();
    setup({ schema: stepperSchema(), initial: { ...STEP1, qwhy00001: "Because" } });
    expect(screen.getByRole("progressbar", { name: /Step 1 of 2/ })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Next" }));
    await u.type(await screen.findByLabelText(/^Why this job/), " I have a ref");
    expect(await screen.findByRole("progressbar", { name: /Step 2 of 3/ })).toBeInTheDocument();
  });

  it("handle.validate() jumps to the first step with a problem", async () => {
    const u = user();
    const ref = createRef<FormRendererHandle>();
    setup({ schema: stepperSchema(), initial: STEP1, handleRef: ref });
    await u.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByLabelText(/^Why this job/);
    await u.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByLabelText(/^Full name/);
    act(() => {
      expect(ref.current?.validate()).toBe(false);
    });
    expect(await screen.findByLabelText(/^Why this job/)).toHaveAttribute("aria-invalid", "true");
  });
});

describe("FormRenderer: checklist", () => {
  const checklist: FormSchema = {
    schemaVersion: 1,
    kind: "checklist",
    settings: { layout: "single" },
    sections: [
      {
        id: "sdocs0001",
        title: "Educational certificates",
        description: "Upload clear scans.",
        items: [
          q({
            id: "qmarks001",
            type: "file",
            label: "Class 12 marksheet",
            required: true,
            help: "PDF or photo",
            validation: { accept: ["pdf", "jpg"], maxFiles: 1 },
          }),
          q({ id: "qdegree01", type: "file", label: "Degree certificate", required: true }),
          q({ id: "qpan00001", type: "file", label: "PAN card", required: true }),
          q({ id: "qrelieve1", type: "date", label: "Date of relieving" }),
          q({ id: "qserved01", type: "yes_no", label: "Served notice period" }),
        ],
      },
    ],
  };
  const ref = (name: string): FileRef[] => [
    { documentId: `d-${name.replace(/[^A-Za-z0-9]/g, "-")}`, filename: name, sizeBytes: 100 },
  ];

  function renderChecklist(extra: Partial<FormRendererProps> = {}, value: AnswerMap = {}) {
    return renderWithProviders(
      <FormRenderer
        schema={checklist}
        mode="checklist"
        value={value}
        onChange={() => undefined}
        itemStatus={{
          qmarks001: { state: "waiting" },
          qdegree01: { state: "verified" },
          qpan00001: { state: "needs_reupload", reason: "The scan is blurred" },
        }}
        {...extra}
      />,
    );
  }

  it("shows a status chip per item and the re-upload reason beside it; is axe-clean", async () => {
    const { container } = renderChecklist(
      {},
      { qdegree01: ref("degree.pdf"), qpan00001: ref("pan.jpg") },
    );
    expect(screen.getByText("Waiting")).toBeInTheDocument();
    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(screen.getByText("Needs re-upload")).toBeInTheDocument();
    const note = screen.getByText("Needs re-upload: The scan is blurred");
    const pan = screen.getByRole("button", { name: /for PAN card/ });
    expect(pan.getAttribute("aria-describedby")).toContain(note.id);
    expect(screen.getByText("Upload clear scans.")).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("derives Waiting / Uploaded for files when the host gives no status", () => {
    renderWithProviders(
      <FormRenderer schema={checklist} mode="checklist" value={{ qpan00001: ref("pan.jpg") }} />,
    );
    expect(screen.getAllByText("Waiting")).toHaveLength(2);
    expect(screen.getByText("Uploaded")).toBeInTheDocument();
  });

  it("a verified item is locked: it can be viewed but not replaced or removed", async () => {
    const u = user();
    const uploader = vi.fn();
    const fileViewer = vi.fn();
    renderChecklist(
      { uploader, fileViewer, lockedIds: ["qdegree01"] },
      { qdegree01: ref("degree.pdf") },
    );
    expect(
      screen.queryByRole("button", { name: /for Degree certificate/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove degree.pdf" })).not.toBeInTheDocument();
    expect(
      screen.getByText("This document is verified and cannot be replaced."),
    ).toBeInTheDocument();
    await u.upload(screen.getByTestId("file-input-qdegree01"), new File(["x"], "new.pdf"));
    expect(uploader).not.toHaveBeenCalled();
    await u.click(screen.getByRole("button", { name: "View degree.pdf" }));
    expect(fileViewer).toHaveBeenCalled();
  });

  it("an item whose status is verified is locked even if the host forgot lockedIds", () => {
    renderChecklist({}, { qdegree01: ref("degree.pdf") });
    expect(screen.queryByRole("button", { name: "Remove degree.pdf" })).not.toBeInTheDocument();
  });

  it("uploads a document and asks for the missing ones on validate()", async () => {
    const u = user();
    const uploader = vi.fn(async (f: File): Promise<FileRef> => ({
      uploadId: "u-" + f.name.replace(/[^A-Za-z0-9]/g, "-"),
      filename: f.name,
      sizeBytes: f.size,
    }));
    const handle = createRef<FormRendererHandle>();
    function Host() {
      const [v, setV] = useState<AnswerMap>({});
      return (
        <FormRenderer
          schema={checklist}
          mode="checklist"
          value={v}
          onChange={setV}
          uploader={uploader}
          handleRef={handle}
          itemStatus={{ qmarks001: { state: "waiting" } }}
        />
      );
    }
    renderWithProviders(<Host />);
    await u.upload(screen.getByTestId("file-input-qmarks001"), new File(["pdf"], "m.pdf"));
    await screen.findByRole("button", { name: "Remove m.pdf" });
    act(() => {
      expect(handle.current?.validate()).toBe(false);
    });
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("link", { name: /Degree certificate/ })).toBeInTheDocument();
    expect(
      within(alert).queryByRole("link", { name: /Class 12 marksheet/ }),
    ).not.toBeInTheDocument();
  });
});

describe("FormRenderer: keyboard only", () => {
  it("a whole application can be completed with Tab, typing, Space and arrow keys", async () => {
    const u = user();
    const handle = createRef<FormRendererHandle>();
    const schema = schemaWith([
      q({ id: "qdrop001", type: "dropdown", label: "Notice period", required: true, options: YN }),
      q({ id: "qyesno01", type: "yes_no", label: "Willing to relocate", required: true }),
      q({ id: "qchecks1", type: "checkboxes", label: "Shifts", required: true, options: YN }),
    ]);
    setup({ schema, handleRef: handle, initial: { qresume: RESUME } });

    const tabTo = async (matcher: RegExp) => {
      for (let i = 0; i < 40; i += 1) {
        await u.tab();
        const el = document.activeElement as HTMLElement | null;
        const name = el?.getAttribute("aria-label") ?? "";
        const labelled = el?.id
          ? (document.querySelector(`label[for="${el.id}"]`)?.textContent ?? "")
          : "";
        const wrapped = el?.closest("label")?.textContent ?? "";
        const legend = el?.closest("fieldset")?.querySelector("legend")?.textContent ?? "";
        if (
          matcher.test(name) ||
          matcher.test(labelled) ||
          matcher.test(wrapped) ||
          (el?.matches("input[type=radio],input[type=checkbox]") && matcher.test(legend))
        )
          return;
      }
      throw new Error(`could not reach ${matcher}`);
    };

    await tabTo(/^Full name/);
    await u.keyboard("Asha Rao");
    await u.tab();
    await u.keyboard("asha@example.com");
    await u.tab();
    await u.keyboard("9876543210");
    await tabTo(/^Notice period/);
    // jsdom does not model arrow keys on a native select; browsers do, so pick the option directly.
    await u.selectOptions(document.activeElement as HTMLSelectElement, "ono00001");
    await tabTo(/^Willing to relocate/);
    await u.keyboard(" ");
    await tabTo(/^Shifts/);
    await u.keyboard(" ");
    await tabTo(/I declare/);
    await u.keyboard(" ");
    expect(harness.last).toMatchObject({
      qfullname: "Asha Rao",
      qemail: "asha@example.com",
      qphone: "9876543210",
      qyesno01: true,
      qchecks1: ["oyes0001"],
      qdeclaration: true,
    });
    expect(harness.last.qdrop001).toBeTruthy();
    act(() => {
      expect(handle.current?.validate()).toBe(true);
    });
  });
});

type User = ReturnType<typeof userEvent.setup>;

/** Press Tab until the focused element is named like `matcher` (aria-label, label, wrapped label, text). */
async function reach(u: User, matcher: RegExp, max = 60): Promise<HTMLElement> {
  for (let i = 0; i < max; i += 1) {
    await u.tab();
    const el = document.activeElement as HTMLElement;
    const label = el.id ? (document.querySelector(`label[for="${el.id}"]`)?.textContent ?? "") : "";
    const names = [
      el.getAttribute("aria-label") ?? "",
      label,
      el.closest("label")?.textContent ?? "",
      el.tagName === "BUTTON" ? (el.textContent ?? "") : "",
    ];
    if (names.some((n) => matcher.test(n))) return el;
  }
  throw new Error(`could not reach ${String(matcher)} by keyboard`);
}

describe("FormRenderer: keyboard only, other widgets", () => {
  it("repeatable rows: add, fill and remove an entry without a mouse", async () => {
    const u = user();
    const schema = schemaWith([
      q({ id: "qeduc0001", type: "education", label: "Education", required: true }),
    ]);
    setup({ schema, initial: { ...STEP1, qdeclaration: true } });
    await reach(u, /^Degree or course/);
    await u.keyboard("BCom");
    await u.tab();
    await u.keyboard("Delhi University");
    await u.tab();
    await u.keyboard("2018");
    await u.tab();
    await u.keyboard("75%");
    await reach(u, /^Add education/);
    await u.keyboard("{Enter}");
    expect(await screen.findByRole("group", { name: "Education 2" })).toBeInTheDocument();
    // focus moved to the first field of the new entry
    expect((document.activeElement as HTMLElement).id).toMatch(/-r2-degree$/);
    await u.keyboard("MCom");
    expect(harness.last.qeduc0001).toEqual([
      { degree: "BCom", institute: "Delhi University", year: 2018, score: "75%" },
      { degree: "MCom", institute: "", year: null, score: "" },
    ]);
    await reach(u, /^Remove education 2/);
    await u.keyboard("{Enter}");
    expect(harness.last.qeduc0001).toHaveLength(1);
    // after Remove the focus returns to the Add button, not to the page top
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add education" })),
    );
  });

  it("stepper: Next and Back are reachable and work from the keyboard", async () => {
    const u = user();
    const onSubmitStep = vi.fn();
    setup({ schema: stepperSchema(), initial: STEP1, onSubmitStep });
    await reach(u, /^Next$/);
    await u.keyboard("{Enter}");
    expect(onSubmitStep).toHaveBeenCalledWith(0);
    const heading = await screen.findByRole("heading", { name: "More about you" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    await reach(u, /^Back$/);
    await u.keyboard(" ");
    expect(await screen.findByLabelText(/^Full name/)).toHaveValue("Asha Rao");
  });

  it("file: the Choose button opens the picker from the keyboard and Remove works with Enter", async () => {
    const u = userEvent.setup({ delay: null, applyAccept: false });
    const uploader = vi.fn(async (file: File): Promise<FileRef> => ({
      uploadId: "up1",
      filename: file.name,
      sizeBytes: file.size,
    }));
    setup({ schema: schemaWith([]), uploader });
    const input = screen.getByTestId("file-input-qresume");
    const opened = vi.spyOn(input as HTMLInputElement, "click");
    await reach(u, /^Choose file for Resume/);
    await u.keyboard("{Enter}");
    expect(opened).toHaveBeenCalledTimes(1);
    await u.upload(input, new File(["%PDF"], "cv.pdf", { type: "application/pdf" }));
    await screen.findByRole("button", { name: "Remove cv.pdf" });
    await reach(u, /^Remove cv.pdf/);
    await u.keyboard("{Enter}");
    expect("qresume" in harness.last).toBe(false);
  });
});
