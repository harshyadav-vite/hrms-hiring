import { describe, expect, it, vi } from "vitest";
import type { JobBuilderSection } from "@/app/registry-types";
import { BUILDER_TABS, buildSectionRegistry, sectionsForTab } from "./sectionRegistry";

const Fake = () => <p>fake</p>;
const section = (id: string, tab: JobBuilderSection["tab"], order: number): JobBuilderSection => ({
  id,
  tab,
  order,
  title: id,
  Component: Fake,
});

describe("job builder section registry", () => {
  it("has the six tabs of CONTRACTS 11 in order, with the public/team-only split of the plan", () => {
    expect(BUILDER_TABS.map((t) => t.id)).toEqual([
      "details",
      "form",
      "test-set",
      "panel",
      "documents",
      "offer-settings",
    ]);
    expect(BUILDER_TABS.map((t) => t.audience)).toEqual([
      "Public",
      "Public",
      "Team only",
      "Team only",
      "Team only",
      "Team only",
    ]);
  });

  it("collects sections from every module file and orders them by `order`", () => {
    const registry = buildSectionRegistry(
      {
        "/src/modules/b/jobBuilderSections.tsx": {
          jobBuilderSections: [section("b2", "form", 20)],
        },
        "/src/modules/a/jobBuilderSections.tsx": {
          jobBuilderSections: [section("a1", "form", 10), section("a9", "panel", 5)],
        },
      },
      { strict: true },
    );
    expect(sectionsForTab(registry, "form", () => true).map((s) => s.id)).toEqual(["a1", "b2"]);
    expect(sectionsForTab(registry, "panel", () => true).map((s) => s.id)).toEqual(["a9"]);
  });

  it("throws on a duplicate id or an unknown tab in strict mode, and logs in production", () => {
    const dup = {
      "/src/modules/a/jobBuilderSections.tsx": { jobBuilderSections: [section("x", "form", 1)] },
      "/src/modules/b/jobBuilderSections.tsx": { jobBuilderSections: [section("x", "form", 2)] },
    };
    expect(() => buildSectionRegistry(dup, { strict: true })).toThrow(
      /Duplicate job builder section id "x"/,
    );
    const bad = {
      "/src/modules/a/jobBuilderSections.tsx": {
        jobBuilderSections: [section("y", "nope" as JobBuilderSection["tab"], 1)],
      },
    };
    expect(() => buildSectionRegistry(bad, { strict: true })).toThrow(/unknown tab/);
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect(buildSectionRegistry(dup, { strict: false }).map((s) => s.id)).toEqual(["x"]);
    expect(spy).toHaveBeenCalled();
    spy.mockRestore();
  });

  it("hides sections whose permission the viewer lacks", () => {
    const secured = { ...section("s", "form", 1), permission: "forms.edit" };
    const registry = buildSectionRegistry(
      {
        "/src/modules/a/jobBuilderSections.tsx": {
          jobBuilderSections: [secured, section("t", "form", 2)],
        },
      },
      { strict: true },
    );
    const only = (granted: string) => (p: string | string[] | undefined) =>
      p === undefined || [p].flat().includes(granted);
    expect(sectionsForTab(registry, "form", only("jobs.view")).map((s) => s.id)).toEqual(["t"]);
    expect(sectionsForTab(registry, "form", only("forms.edit")).map((s) => s.id)).toEqual([
      "s",
      "t",
    ]);
  });
});
