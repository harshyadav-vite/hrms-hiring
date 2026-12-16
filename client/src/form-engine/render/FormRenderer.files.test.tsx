import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { renderWithProviders } from "@/test/render";
import { defaultApplicationSchema } from "../engine/defaults";
import type { FileRef, Question } from "../schema";
import { FormRenderer, type FormRendererHandle } from "./FormRenderer";
import { DECL, RESUME, harness, q, schemaWith, setup } from "./testUtils";

vi.setConfig({ testTimeout: 30000 });

const user = () => userEvent.setup({ delay: null, applyAccept: false });
const pdf = (name = "cv.pdf", body = "%PDF") => new File([body], name, { type: "application/pdf" });

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const okUploader = () =>
  vi.fn<(file: File, q: Question) => Promise<FileRef>>(async (file) => ({
    uploadId: `up-${file.name.replace(/[^A-Za-z0-9]/g, "-")}`,
    filename: file.name,
    sizeBytes: file.size,
  }));

describe("FormRenderer: file questions", () => {
  it("uploads the moment a file is picked, lists it, and removes it", async () => {
    const u = user();
    const uploader = okUploader();
    setup({ schema: defaultApplicationSchema(DECL), uploader });
    await u.upload(screen.getByTestId("file-input-qresume"), pdf());
    expect(uploader).toHaveBeenCalledTimes(1);
    expect(uploader.mock.calls[0]?.[1].id).toBe("qresume");
    await waitFor(() =>
      expect(harness.last.qresume).toEqual([
        { uploadId: "up-cv-pdf", filename: "cv.pdf", sizeBytes: 4 },
      ]),
    );
    const list = await screen.findByRole("list", { name: /Files for Resume/ });
    expect(within(list).getByText("cv.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Replace file for Resume/ })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Remove cv.pdf" }));
    expect("qresume" in harness.last).toBe(false);
  });

  it("shows progress while uploading and announces completion", async () => {
    const u = user();
    const gate = deferred<FileRef>();
    const uploader = vi.fn(() => gate.promise);
    setup({ schema: defaultApplicationSchema(DECL), uploader });
    await u.upload(screen.getByTestId("file-input-qresume"), pdf());
    expect(screen.getByRole("progressbar", { name: "Uploading cv.pdf" })).toBeInTheDocument();
    await act(async () => gate.resolve({ uploadId: "u9", filename: "cv.pdf", sizeBytes: 4 }));
    await waitFor(() => expect(screen.queryByRole("progressbar")).not.toBeInTheDocument());
    expect(screen.getByRole("status")).toHaveTextContent("Uploaded cv.pdf");
  });

  it("a failed upload offers Retry and Dismiss; retry succeeds", async () => {
    const u = user();
    let fail = true;
    const uploader = vi.fn(async (file: File): Promise<FileRef> => {
      if (fail) throw new Error("network");
      return { uploadId: "u2", filename: file.name, sizeBytes: file.size };
    });
    setup({ schema: defaultApplicationSchema(DECL), uploader });
    await u.upload(screen.getByTestId("file-input-qresume"), pdf());
    const retry = await screen.findByRole("button", { name: "Retry upload of cv.pdf" });
    expect(screen.getByText("Upload failed.")).toBeInTheDocument();
    fail = false;
    await u.click(retry);
    await waitFor(() =>
      expect(harness.last.qresume).toEqual([{ uploadId: "u2", filename: "cv.pdf", sizeBytes: 4 }]),
    );
    expect(uploader).toHaveBeenCalledTimes(2);
  });

  it("refuses a wrong type, an oversize file and too many files before any upload", async () => {
    const u = user();
    const uploader = okUploader();
    const schema = schemaWith([
      q({
        id: "qdocs0001",
        type: "file",
        label: "Certificates",
        validation: { accept: ["pdf", "jpg"], maxSizeMb: 1, maxFiles: 2 },
      }),
    ]);
    setup({ schema, uploader, initial: { qresume: RESUME } });
    const input = screen.getByTestId("file-input-qdocs0001");
    await u.upload(input, new File(["x"], "virus.exe"));
    expect(
      screen.getByText(/virus.exe: Upload PDF, JPG only/, { selector: "li" }),
    ).toBeInTheDocument();
    await u.upload(input, new File([new Uint8Array(1024 * 1024 + 1)], "big.pdf"));
    expect(
      screen.getByText(/big.pdf: Each file must be 1 MB or smaller/, { selector: "li" }),
    ).toBeInTheDocument();
    await u.upload(input, [pdf("a.pdf"), pdf("b.pdf"), pdf("c.pdf")]);
    expect(
      screen.getByText(/c.pdf: Upload at most 2 files/, { selector: "li" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(uploader).toHaveBeenCalledTimes(2));
    expect(uploader.mock.calls.map((c) => c[0].name)).toEqual(["a.pdf", "b.pdf"]);
    await waitFor(() => expect(harness.last.qdocs0001).toHaveLength(2));
    expect(screen.getByRole("button", { name: /Maximum 2 files/ })).toBeDisabled();
  });

  it("preview never uploads", async () => {
    const uploader = okUploader();
    renderWithProviders(
      <FormRenderer
        schema={defaultApplicationSchema(DECL)}
        mode="preview"
        value={{}}
        uploader={uploader}
      />,
    );
    expect(screen.getByRole("button", { name: /Choose file for Resume/ })).toBeDisabled();
    expect(screen.getByText("Uploads are switched off in the preview.")).toBeInTheDocument();
    expect(uploader).not.toHaveBeenCalled();
  });

  it("a view link calls fileViewer", async () => {
    const u = user();
    const fileViewer = vi.fn();
    setup({ schema: defaultApplicationSchema(DECL), initial: { qresume: RESUME }, fileViewer });
    await u.click(screen.getByRole("button", { name: "View cv.pdf" }));
    expect(fileViewer).toHaveBeenCalledWith(RESUME[0]);
  });

  it("a hidden file question keeps no answer even if its upload finishes later", async () => {
    const u = user();
    const gate = deferred<FileRef>();
    const schema = schemaWith([
      q({ id: "qgate001", type: "yes_no", label: "Have a licence" }),
      q({
        id: "qlicence1",
        type: "file",
        label: "Licence copy",
        conditions: { all: [{ questionId: "qgate001", op: "equals", value: true }] },
      }),
    ]);
    setup({ schema, initial: { qgate001: true, qresume: RESUME }, uploader: () => gate.promise });
    await u.upload(screen.getByTestId("file-input-qlicence1"), pdf("l.pdf"));
    await u.click(
      within(screen.getByRole("group", { name: /^Have a licence/ })).getByRole("radio", {
        name: "No",
      }),
    );
    await act(async () => gate.resolve({ uploadId: "u3", filename: "l.pdf", sizeBytes: 4 }));
    expect("qlicence1" in harness.last).toBe(false);
  });
});

describe("FormRenderer: education and experience", () => {
  const schema = schemaWith([
    q({
      id: "qeduc0001",
      type: "education",
      label: "Education",
      required: true,
      validation: { minRows: 2 },
    }),
    q({ id: "qexper001", type: "experience", label: "Experience" }),
  ]);

  it("a required group starts with one entry; rows are fieldsets with legends; rows add and remove", async () => {
    const u = user();
    const { container } = setup({ schema, initial: { qresume: RESUME } });
    const group = screen.getByRole("group", { name: /^Education\s*\(required\)/ });
    expect(within(group).getByRole("group", { name: "Education 1" })).toBeInTheDocument();
    await u.type(screen.getByLabelText("Degree or course"), "BCom");
    await u.type(screen.getByLabelText("School, college or university"), "Delhi University");
    await u.type(screen.getByLabelText("Year of passing"), "2018");
    await u.type(screen.getByLabelText("Percentage or CGPA"), "75%");
    expect(harness.last.qeduc0001).toEqual([
      { degree: "BCom", institute: "Delhi University", year: 2018, score: "75%" },
    ]);
    await u.click(within(group).getByRole("button", { name: "Add education" }));
    expect(within(group).getByRole("group", { name: "Education 2" })).toBeInTheDocument();
    expect(harness.last.qeduc0001).toHaveLength(2);
    await u.click(within(group).getByRole("button", { name: "Remove education 2" }));
    expect(harness.last.qeduc0001).toHaveLength(1);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("shows the minimum-rows message and a per-entry hint after validate()", async () => {
    const ref = createRef<FormRendererHandle>();
    const u = user();
    setup({ schema, handleRef: ref, initial: { qresume: RESUME } });
    await u.type(screen.getByLabelText("Degree or course"), "BCom");
    act(() => {
      expect(ref.current?.validate()).toBe(false);
    });
    expect(await screen.findAllByText(/Add at least 2 entries/)).not.toHaveLength(0);
    expect(screen.getByText(/Fill in every required field of this entry/)).toBeInTheDocument();
  });

  it("experience: current job disables the end date and stores to as null", async () => {
    const u = user();
    setup({ schema, initial: { qresume: RESUME } });
    await u.click(screen.getByRole("button", { name: "Add experience" }));
    await u.type(screen.getByLabelText("Company"), "Acme");
    await u.type(screen.getByLabelText("Role"), "Auditor");
    await u.type(screen.getByLabelText("From (DD-MM-YYYY)"), "01-04-2018");
    await u.type(screen.getByLabelText("To (DD-MM-YYYY)"), "31-03-2020");
    expect(harness.last.qexper001).toEqual([
      { company: "Acme", role: "Auditor", from: "2018-04-01", to: "2020-03-31", current: false },
    ]);
    await u.click(screen.getByRole("checkbox", { name: "I currently work here" }));
    expect(screen.getByLabelText("To (DD-MM-YYYY)")).toBeDisabled();
    expect(harness.last.qexper001).toEqual([
      { company: "Acme", role: "Auditor", from: "2018-04-01", to: null, current: true },
    ]);
  });
});

describe("FormRenderer: degree suggestions (U55)", () => {
  const withSuggestions = schemaWith([
    q({ id: "qeduc0001", type: "education", label: "Education", degreeSuggestions: ["B.Com", "M.Com", "MBA"] }),
  ]);

  it("offers the suggested degrees on the degree field and still takes free text", async () => {
    const u = user();
    const { container } = setup({ schema: withSuggestions, initial: { qresume: RESUME } });
    await u.click(screen.getByRole("button", { name: "Add education" }));
    const field = screen.getByLabelText("Degree or course");
    const listId = field.getAttribute("list");
    expect(listId).toBeTruthy();
    const options = Array.from(document.querySelectorAll(`#${listId} option`)).map((o) => o.getAttribute("value"));
    expect(options).toEqual(["B.Com", "M.Com", "MBA"]);
    await u.type(field, "Diploma in Taxation");
    expect(harness.last.qeduc0001).toEqual([{ degree: "Diploma in Taxation", institute: "", year: null, score: "" }]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("has no list when the question has no suggestions", async () => {
    const u = user();
    setup({ schema: schemaWith([q({ id: "qeduc0001", type: "education", label: "Education" })]), initial: { qresume: RESUME } });
    await u.click(screen.getByRole("button", { name: "Add education" }));
    expect(screen.getByLabelText("Degree or course")).not.toHaveAttribute("list");
  });
});
