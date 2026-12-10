import { act, screen, waitFor } from "@testing-library/react";
import { createRef } from "react";
import { renderWithProviders } from "@/test/render";
import { defaultApplicationSchema } from "../engine/defaults";
import type { AnswerMap } from "../schema";
import { FormRenderer, type FormRendererHandle } from "./FormRenderer";
import { DECL, RESUME, q, schemaWith } from "./testUtils";

/** BUG-U34-02: the first invalid control takes focus and is described by its visible error. */
const DEFAULT_DONE: AnswerMap = {
  qfullname: "Asha Rao",
  qemail: "asha@example.com",
  qphone: "9876543210",
  qresume: RESUME,
  qdeclaration: true,
};

function submitEmpty(schema: ReturnType<typeof schemaWith>, value: AnswerMap) {
  const handle = createRef<FormRendererHandle>();
  renderWithProviders(
    <FormRenderer
      schema={schema}
      mode="apply"
      value={value}
      onChange={() => undefined}
      handleRef={handle}
    />,
  );
  act(() => {
    expect(handle.current?.validate()).toBe(false);
  });
}

function expectFocusedAndDescribed(name: RegExp | string, role: "textbox" | "button") {
  const control = screen.getByRole(role, { name });
  return waitFor(() => {
    expect(document.activeElement).toBe(control);
    expect(control).toHaveAttribute("aria-invalid", "true");
    const ids = (control.getAttribute("aria-describedby") ?? "").split(/\s+/);
    const errorId = ids.find((id) => id.endsWith("-error"));
    expect(errorId, "aria-describedby includes the error id").toBeTruthy();
    const error = document.getElementById(errorId as string);
    expect(error).toBeVisible();
    expect(error).toHaveTextContent("This field is required.");
  });
}

describe("FormRenderer: focus after a failed submit", () => {
  const text = q({ id: "qtext001", type: "short_text", label: "Current employer", required: true });
  const file = q({
    id: "qfile001",
    type: "file",
    label: "Certificate",
    required: true,
    validation: { accept: ["pdf"], maxFiles: 1 },
  });

  it("focuses the first invalid question (a text answer before a file answer)", async () => {
    submitEmpty(schemaWith([text, file]), DEFAULT_DONE);
    await expectFocusedAndDescribed(/^Current employer/, "textbox");
  });

  it("focuses the Choose file button, with aria-invalid and its error, when only the file is missing", async () => {
    submitEmpty(schemaWith([text, file]), { ...DEFAULT_DONE, qtext001: "Acme" });
    await expectFocusedAndDescribed("Choose file for Certificate", "button");
  });

  it("an empty default form puts focus on the resume button (the resume comes first in apply order)", async () => {
    submitEmpty(defaultApplicationSchema(DECL), { qemail: "asha@example.com" });
    await expectFocusedAndDescribed("Choose file for Resume", "button");
  });
});
