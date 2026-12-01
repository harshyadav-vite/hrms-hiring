import axe from "axe-core";

/**
 * Run axe-core (WCAG 2.1 A/AA rules) over a rendered tree and return readable violation lines; an empty
 * array means clean. Colour contrast cannot be computed in jsdom, so it is covered by the token test
 * (`theme/tokens.test.ts`) instead.
 */
export async function axeViolations(root: HTMLElement): Promise<string[]> {
  const result = await axe.run(root, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    rules: { "color-contrast": { enabled: false } },
  });
  return result.violations.map(
    (v) => `${v.id}: ${v.help} -> ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`,
  );
}
