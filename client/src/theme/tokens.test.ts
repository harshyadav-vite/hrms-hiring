import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { ThemeProvider } from "@mui/material/styles";
import { readFileSync } from "node:fs";
import { applyBranding } from "./branding";
import { contrastRatio, darkenToContrast, isHexColor, readableOn } from "./contrast";
import { muiTheme } from "./muiTheme";
import { contrastPairs, cssVariables, heading, primary, PRIMARY_SHADES, TONES } from "./tokens";

describe("contrast helpers", () => {
  it("matches known WCAG ratios", () => {
    expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 1);
    expect(contrastRatio("#777777", "#FFFFFF")).toBeCloseTo(4.48, 1);
  });
  it("darkens a colour until it reads on white", () => {
    expect(
      contrastRatio(darkenToContrast("#E8692E", "#FFFFFF", 4.5), "#FFFFFF"),
    ).toBeGreaterThanOrEqual(4.5);
  });
  it("picks the readable text colour", () => {
    expect(readableOn("#1B2A4A")).toBe("#FFFFFF");
    expect(readableOn("#FFD84D")).toBe("#111827");
  });
  it("recognises hex colours only", () => {
    expect(isHexColor("#abc")).toBe(true);
    expect(isHexColor("red")).toBe(false);
    expect(isHexColor("#12345")).toBe(false);
    expect(isHexColor("#fff; background:url(x)")).toBe(false);
  });
});

describe("documented colour pairs (accessibility guide, section 5)", () => {
  it.each(contrastPairs().map((p) => [p.name, p] as const))("%s", (_name, pair) => {
    expect(contrastRatio(pair.fg, pair.bg)).toBeGreaterThanOrEqual(pair.min);
  });
  it("covers every chip tone", () => {
    const names = contrastPairs().map((p) => p.name);
    for (const tone of TONES) expect(names).toContain(`chip ${tone}`);
  });
});

describe("globals.css mirrors tokens.ts", () => {
  const css = readFileSync("src/styles/globals.css", "utf8");
  const root = /:root\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
  const declared = new Map(
    [...root.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [
      m[1] as string,
      (m[2] as string).trim(),
    ]),
  );

  it("declares exactly the variables of cssVariables()", () => {
    expect([...declared.keys()].sort()).toEqual(Object.keys(cssVariables()).sort());
  });
  it.each(Object.entries(cssVariables()))("%s has the same value", (name, value) => {
    expect(declared.get(name)?.toLowerCase()).toBe(value.toLowerCase());
  });
  it("defines the Tailwind theme and the contract variables", () => {
    expect(css).toContain("@theme inline");
    for (const v of [
      "--brand",
      "--accent",
      "--surface",
      "--surface-2",
      "--ink-1",
      "--ink-4",
      "--line",
      "--focus",
      "--radius",
      "--row-h-compact",
      "--row-h",
      "--font-body",
      "--font-heading",
    ]) {
      expect(declared.has(v)).toBe(true);
    }
    for (const tone of TONES) {
      expect(declared.has(`--chip-${tone}-bg`)).toBe(true);
      expect(declared.has(`--chip-${tone}-fg`)).toBe(true);
    }
  });
});

describe("primary scale and v1.7 tokens", () => {
  const css = readFileSync("src/styles/globals.css", "utf8");
  const theme = /@theme inline\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";

  it("has 11 shades in both files and in the Tailwind theme", () => {
    expect(PRIMARY_SHADES).toHaveLength(11);
    for (const shade of PRIMARY_SHADES) {
      expect(css.toLowerCase()).toContain(`--primary-${shade}: ${primary[shade].toLowerCase()};`);
      expect(theme).toContain(`--color-primary-${shade}: var(--primary-${shade});`);
    }
  });
  it("keeps the navy brand as shade 600", () => {
    expect(primary[600].toLowerCase()).toBe("#1b2a4a");
  });
  it.each(PRIMARY_SHADES.filter((s) => s >= 600))("primary-%s is text-safe on white", (shade) => {
    expect(contrastRatio(primary[shade], "#FFFFFF")).toBeGreaterThanOrEqual(4.5);
  });
  it.each(PRIMARY_SHADES.filter((s) => s <= 200))("ink-1 reads on primary-%s", (shade) => {
    expect(contrastRatio("#111827", primary[shade])).toBeGreaterThanOrEqual(4.5);
  });
  it("defines 6 px control and 8 px card radii", () => {
    expect(cssVariables()["--radius"]).toBe("6px");
    expect(cssVariables()["--radius-card"]).toBe("8px");
    expect(theme).toContain("--radius-card: var(--radius-card);");
    expect(theme).toContain("--radius-ui: var(--radius);");
  });
  it("defines the heading scale 20 / 16 / 14 px semibold", () => {
    expect([heading.h1.size, heading.h2.size, heading.h3.size]).toEqual(["20px", "16px", "14px"]);
    expect(heading.weight).toBe(600);
    for (const level of ["h1", "h2", "h3"]) {
      expect(theme).toContain(`--text-${level}: var(--${level}-size);`);
    }
  });
});

describe("applyBranding", () => {
  afterEach(() => applyBranding(null));

  it("overrides brand and accent and derives readable text colours", () => {
    applyBranding({ primary: "#0B5D3B", accent: "#FFD84D" });
    const s = document.documentElement.style;
    expect(s.getPropertyValue("--brand")).toBe("#0B5D3B");
    expect(s.getPropertyValue("--on-brand")).toBe("#FFFFFF");
    expect(s.getPropertyValue("--accent")).toBe("#FFD84D");
    expect(s.getPropertyValue("--on-accent")).toBe("#111827");
    expect(contrastRatio(s.getPropertyValue("--accent-text"), "#FFFFFF")).toBeGreaterThanOrEqual(
      4.5,
    );
  });
  it("ignores invalid values and restores defaults when cleared", () => {
    applyBranding({ primary: "url(javascript:alert(1))", accent: "#E8692E", headingFont: "x;y" });
    const s = document.documentElement.style;
    expect(s.getPropertyValue("--brand")).toBe("");
    expect(s.getPropertyValue("--font-heading")).toBe("");
    applyBranding(null);
    expect(s.getPropertyValue("--accent")).toBe("");
  });
});

describe("MUI theme density", () => {
  it("defaults controls to small", () => {
    const d = muiTheme.components;
    expect(d?.MuiButton?.defaultProps?.size).toBe("small");
    expect(d?.MuiTextField?.defaultProps?.size).toBe("small");
    expect(d?.MuiCheckbox?.defaultProps?.size).toBe("small");
  });
  it("uses 14 px Inter-based typography", () => {
    expect(muiTheme.typography.fontSize).toBe(14);
    expect(muiTheme.typography.fontFamily).toContain("--font-body");
  });
  it("renders under ThemeProvider", () => {
    expect(renderToString(createElement(ThemeProvider, { theme: muiTheme }, "ok"))).toContain("ok");
  });
});
