import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { axeViolations } from "@/test/axe";
import { mountBuilder } from "./testkit";

const APP_KEY = "hrms.formBuilder.application.showPreview";
const LIST_KEY = "hrms.formBuilder.checklist.showPreview";

const preview = () => <p>Preview body</p>;

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("form preview toggle", () => {
  it("is hidden by default and the toggle is offered at every width", () => {
    mountBuilder({ renderPreview: preview });
    const toggle = screen.getByRole("button", { name: "Show form preview" });
    // no width-specific hiding class: the same toggle serves phones and desktops
    expect(toggle.className).not.toMatch(/lg:hidden/);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Preview body")).toBeNull();
    expect(screen.getByRole("complementary", { name: "Live preview", hidden: true })).toHaveClass("hidden");
  });

  it("shows and hides the preview with the toggle", async () => {
    const h = mountBuilder({ renderPreview: preview });
    await h.user.click(screen.getByRole("button", { name: "Show form preview" }));
    const aside = screen.getByRole("complementary", { name: "Live preview" });
    expect(aside).not.toHaveClass("hidden");
    expect(aside).toHaveTextContent("Preview body");
    const hide = screen.getByRole("button", { name: "Hide form preview" });
    expect(hide).toHaveAttribute("aria-controls", aside.id);
    await h.user.click(hide);
    expect(screen.queryByText("Preview body")).toBeNull();
    expect(screen.getByRole("button", { name: "Show form preview" })).toBeInTheDocument();
  });

  it("remembers the choice after a remount", async () => {
    const first = mountBuilder({ renderPreview: preview });
    await first.user.click(screen.getByRole("button", { name: "Show form preview" }));
    expect(window.localStorage.getItem(APP_KEY)).toBe("1");
    first.result.unmount();
    mountBuilder({ renderPreview: preview });
    expect(screen.getByRole("button", { name: "Hide form preview" })).toBeInTheDocument();
    expect(screen.getByText("Preview body")).toBeInTheDocument();
  });

  it("keeps separate choices for the application form and the checklist", async () => {
    const app = mountBuilder({ renderPreview: preview });
    await app.user.click(screen.getByRole("button", { name: "Show form preview" }));
    app.result.unmount();
    mountBuilder({ kind: "checklist", renderPreview: preview });
    // the checklist builder names what is previewed, and is still hidden
    const toggle = screen.getByRole("button", { name: "Show checklist preview" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(window.localStorage.getItem(LIST_KEY)).toBeNull();
  });

  it("falls back to hidden, and still toggles, when storage is blocked", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const h = mountBuilder({ renderPreview: preview });
    expect(screen.queryByText("Preview body")).toBeNull();
    await h.user.click(screen.getByRole("button", { name: "Show form preview" }));
    expect(screen.getByText("Preview body")).toBeInTheDocument();
  });

  it("has no toggle when the host gives no preview", () => {
    mountBuilder();
    expect(screen.queryByRole("button", { name: /preview/i })).toBeNull();
  });

  it("is free of accessibility violations with the preview hidden and shown", async () => {
    const h = mountBuilder({ renderPreview: preview });
    expect(await axeViolations(h.result.container)).toEqual([]);
    await h.user.click(screen.getByRole("button", { name: "Show form preview" }));
    expect(await axeViolations(h.result.container)).toEqual([]);
  });
});
