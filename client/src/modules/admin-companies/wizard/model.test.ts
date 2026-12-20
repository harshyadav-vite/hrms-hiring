import {
  buildPayload,
  chooseProblems,
  EMPTY_VALUES,
  initialMasterChoices,
  initialTemplateChoices,
  originsFromDomains,
  slugify,
  stepOfServerField,
} from "./model";

describe("slugify", () => {
  it.each([
    ["Newco Pvt. Ltd.", "newco"],
    ["Acme & Sons LLP", "acme-and-sons"],
    ["  123 Alpha Beta  ", "alpha-beta"],
    ["Ünï Corp", "n-corp"],
    ["", ""],
  ])("%s -> %s", (input, expected) => {
    expect(slugify(input)).toBe(expected);
  });
  it("never ends with a hyphen and stays within 49 characters", () => {
    const slug = slugify("a".repeat(48) + " b");
    expect(slug.length).toBeLessThanOrEqual(49);
    expect(slug.endsWith("-")).toBe(false);
  });
});

describe("originsFromDomains", () => {
  it("suggests the bare and www origins once per domain", () => {
    expect(originsFromDomains("newco.in\nwww.other.in")).toBe(
      "https://newco.in\nhttps://www.newco.in\nhttps://www.other.in",
    );
  });
});

describe("buildPayload", () => {
  const values = {
    ...EMPTY_VALUES,
    name: "Newco",
    code: "newco",
    slug: "newco",
    domains: "newco.in",
    origins: "https://newco.in",
    brandingSource: "vdtc",
  };
  it("sends the code upper-case, every master kind, and copy sources only when copying", () => {
    const masters = initialMasterChoices();
    masters.departments = { mode: "copy", source: "vdtc" };
    const templates = initialTemplateChoices();
    templates.stages = { copy: true, source: "vdtc" };
    const payload = buildPayload(values, masters, templates, [
      { userId: "u1", fullName: "A", email: "a@x.in", roles: ["hr_admin"] },
    ]);
    expect(payload.code).toBe("NEWCO");
    expect(payload.branding.source).toBe("vdtc");
    expect(payload.masters).toHaveLength(9);
    expect(payload.masters.find((m) => m.kind === "departments")).toEqual({
      kind: "departments",
      mode: "copy",
      source: "vdtc",
    });
    expect(payload.masters.find((m) => m.kind === "employment-types")).toEqual({
      kind: "employment-types",
      mode: "standard",
    });
    expect(payload.stages).toEqual({ mode: "copy", source: "vdtc" });
    expect(payload.emailTemplates).toEqual({ mode: "standard" });
    expect(payload.members).toEqual([{ userId: "u1", roles: ["hr_admin"] }]);
  });
  it("omits the branding source for the default look", () => {
    const payload = buildPayload(
      { ...values, brandingSource: "" },
      initialMasterChoices(),
      initialTemplateChoices(),
      [],
    );
    expect(payload.branding.source).toBeUndefined();
  });
});

describe("chooseProblems", () => {
  it("asks for a source when copying and a role for each person", () => {
    const masters = initialMasterChoices();
    masters.skills = { mode: "copy", source: "" };
    const templates = initialTemplateChoices();
    templates.emailTemplates = { copy: true, source: "" };
    expect(chooseProblems(masters, templates, [], 2)).toEqual([
      "Skills: choose the company to copy from.",
      "Email templates: choose the company to copy from.",
    ]);
    expect(
      chooseProblems(
        masters,
        templates,
        [{ userId: "u", fullName: "Ravi", email: "", roles: [] }],
        3,
      ),
    ).toEqual(["Ravi: choose at least one role."]);
  });
});

describe("stepOfServerField", () => {
  it.each([
    ["slug", 0],
    ["domains", 1],
    ["brandTokens", 1],
    ["masters.2.source", 2],
    ["stages.source", 2],
    ["members.0.roles", 3],
  ])("%s -> step %i", (key, step) => {
    expect(stepOfServerField(key)).toBe(step);
  });
});
