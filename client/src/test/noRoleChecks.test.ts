/**
 * Authorisation is by permission key, never by role name (frontend guide, principle 4). The ESLint
 * rule in eslint.config.js catches `x.role === ...`; this test also fails on the other common shapes,
 * so the rule holds even if the lint config changes.
 */
const sources = import.meta.glob("/src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

// Patterns are assembled so this file does not match itself.
const banned: Array<[string, RegExp]> = [
  ["role comparison", new RegExp(["\\brole", "\\s*[!=]==?\\s*[\"'`]"].join(""))],
  ["roles.includes", new RegExp(["roles", "\\.includes\\("].join(""))],
  ["roles.some", new RegExp(["roles", "\\.some\\("].join(""))],
  ["roles.indexOf", new RegExp(["roles", "\\.indexOf\\("].join(""))],
  [
    "literal on the left",
    new RegExp(
      [
        "[\"'](?:hr_admin|recruiter|hiring_manager|panel_member|technical_admin)[\"']\\s*[!=]==?\\s*\\w*\\.?role",
      ].join(""),
    ),
  ],
];

describe("no role-name checks in client code", () => {
  const files = Object.entries(sources).filter(([name]) => !name.endsWith("noRoleChecks.test.ts"));

  it("scans the source tree", () => {
    expect(files.length).toBeGreaterThan(10);
  });

  it.each(banned)("has no %s", (_label, pattern) => {
    const offenders = files.filter(([, text]) => pattern.test(text)).map(([name]) => name);
    expect(offenders).toEqual([]);
  });
});
