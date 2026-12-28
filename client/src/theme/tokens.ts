import { contrastRatio } from "./contrast";

/**
 * Design tokens: the single source of truth for colour, type and density (frontend guide, Styling).
 * They are mirrored in three places that must agree:
 *   - CSS custom properties in `styles/globals.css` (a vitest checks the two files match),
 *   - the Tailwind 4 `@theme` block (which only points at those variables),
 *   - the MUI theme (`theme/muiTheme.ts`), whose component overrides read the variables.
 * Company branding overrides `--brand` / `--accent` at runtime (`theme/branding.ts`).
 * Light mode only (M05).
 */

/** AS-17: default brand tokens until a company edits them. */
export const DEFAULT_BRAND = "#1B2A4A";
export const DEFAULT_ACCENT = "#E8692E";

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";
export const TONES: readonly Tone[] = ["neutral", "info", "success", "warning", "danger", "accent"];

export const color = {
  brand: DEFAULT_BRAND,
  /** Text/icon colour on a brand-coloured surface. */
  onBrand: "#FFFFFF",
  /** Brand as text on white (adjusted at runtime if a company brand is too light). */
  brandText: DEFAULT_BRAND,
  accent: DEFAULT_ACCENT,
  onAccent: "#111827",
  /** Accent as text on white (the raw accent is only a 3:1 UI colour). */
  accentText: "#C2410C",
  surface: "#FFFFFF",
  surface2: "#F4F6F9",
  surface3: "#E8ECF2",
  ink1: "#111827",
  ink2: "#374151",
  ink3: "#4B5563",
  ink4: "#5B6472",
  /** Decorative separators (not needed to identify a control, so no contrast requirement). */
  line: "#D5DAE2",
  /** Boundaries of inputs and other controls: 3:1 against white (WCAG 1.4.11). */
  lineStrong: "#7C8698",
  focus: "#1D4ED8",
  danger: "#B42318",
  success: "#14612E",
  warning: "#7A4B00",
} as const;

/**
 * Primary scale built from the navy brand (#1B2A4A is shade 600). 50-200 are light tints for hover,
 * selected rows and soft backgrounds (text on them is ink-1); 600-950 are text-safe on white.
 * Unlike --brand it is never overridden by company branding.
 */
export const PRIMARY_SHADES = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950] as const;
export type PrimaryShade = (typeof PRIMARY_SHADES)[number];
export const primary: Record<PrimaryShade, string> = {
  50: "#F3F6FB",
  100: "#E5EBF5",
  200: "#C9D4E8",
  300: "#A1B2D3",
  400: "#6D84B2",
  500: "#3F5890",
  600: "#1B2A4A",
  700: "#17243F",
  800: "#121D33",
  900: "#0D1527",
  950: "#080E1A",
};

export const chip: Record<Tone, { bg: string; fg: string }> = {
  neutral: { bg: "#EEF1F5", fg: "#374151" },
  info: { bg: "#E1EEFB", fg: "#124A8C" },
  success: { bg: "#E0F3E6", fg: "#14612E" },
  warning: { bg: "#FDF0D2", fg: "#7A4B00" },
  danger: { bg: "#FBE3E1", fg: "#A4251B" },
  accent: { bg: "#FCE8DC", fg: "#8C3407" },
};

export const font = {
  body: '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  heading: '"Cormorant Garamond", Georgia, "Times New Roman", serif',
} as const;

export const density = {
  /** Controls (buttons, inputs): `rounded-ui`. */
  radius: "6px",
  /** Cards and dialogs: `rounded-card`. */
  radiusCard: "8px",
  rowHCompact: "32px",
  rowH: "40px",
  /** Base font size of staff screens (px). */
  baseFontPx: 14,
} as const;

/** Heading scale: page h1 20 px, card h2 16 px, sub-heading h3 14 px, all semibold. Tailwind: `text-h1` ... `text-h3`. */
export const heading = {
  h1: { size: "20px", line: "28px" },
  h2: { size: "16px", line: "24px" },
  h3: { size: "14px", line: "20px" },
  weight: 600,
} as const;

/** Every CSS variable the app defines on :root, in the order they appear in globals.css. */
export function cssVariables(): Record<string, string> {
  const vars: Record<string, string> = {
    "--brand": color.brand,
    "--on-brand": color.onBrand,
    "--brand-text": color.brandText,
    "--accent": color.accent,
    "--on-accent": color.onAccent,
    "--accent-text": color.accentText,
    "--surface": color.surface,
    "--surface-2": color.surface2,
    "--surface-3": color.surface3,
    "--ink-1": color.ink1,
    "--ink-2": color.ink2,
    "--ink-3": color.ink3,
    "--ink-4": color.ink4,
    "--line": color.line,
    "--line-strong": color.lineStrong,
    "--focus": color.focus,
    "--danger": color.danger,
    "--success": color.success,
    "--warning": color.warning,
  };
  for (const tone of TONES) {
    vars[`--chip-${tone}-bg`] = chip[tone].bg;
    vars[`--chip-${tone}-fg`] = chip[tone].fg;
  }
  for (const shade of PRIMARY_SHADES) vars[`--primary-${shade}`] = primary[shade];
  vars["--radius"] = density.radius;
  vars["--radius-card"] = density.radiusCard;
  for (const level of ["h1", "h2", "h3"] as const) {
    vars[`--${level}-size`] = heading[level].size;
    vars[`--${level}-line`] = heading[level].line;
  }
  vars["--heading-weight"] = String(heading.weight);
  vars["--row-h-compact"] = density.rowHCompact;
  vars["--row-h"] = density.rowH;
  vars["--font-body"] = font.body;
  vars["--font-heading"] = font.heading;
  return vars;
}

export interface ContrastPair {
  name: string;
  fg: string;
  bg: string;
  /** 4.5 for text, 3 for UI components, focus indicators and large text. */
  min: 4.5 | 3;
}

/** Documented colour pairs. A vitest asserts every one meets its ratio (accessibility guide, section 5). */
export function contrastPairs(): ContrastPair[] {
  const c = color;
  const pairs: ContrastPair[] = [
    { name: "ink-1 on surface", fg: c.ink1, bg: c.surface, min: 4.5 },
    { name: "ink-2 on surface", fg: c.ink2, bg: c.surface, min: 4.5 },
    { name: "ink-3 on surface", fg: c.ink3, bg: c.surface, min: 4.5 },
    { name: "ink-4 on surface", fg: c.ink4, bg: c.surface, min: 4.5 },
    { name: "ink-1 on surface-2", fg: c.ink1, bg: c.surface2, min: 4.5 },
    { name: "ink-3 on surface-2", fg: c.ink3, bg: c.surface2, min: 4.5 },
    { name: "ink-4 on surface-2", fg: c.ink4, bg: c.surface2, min: 4.5 },
    { name: "ink-2 on surface-3", fg: c.ink2, bg: c.surface3, min: 4.5 },
    { name: "on-brand on brand", fg: c.onBrand, bg: c.brand, min: 4.5 },
    { name: "brand-text on surface", fg: c.brandText, bg: c.surface, min: 4.5 },
    { name: "brand-text on surface-2", fg: c.brandText, bg: c.surface2, min: 4.5 },
    { name: "on-accent on accent", fg: c.onAccent, bg: c.accent, min: 4.5 },
    { name: "accent-text on surface", fg: c.accentText, bg: c.surface, min: 4.5 },
    { name: "danger on surface", fg: c.danger, bg: c.surface, min: 4.5 },
    { name: "success on surface", fg: c.success, bg: c.surface, min: 4.5 },
    { name: "warning on surface", fg: c.warning, bg: c.surface, min: 4.5 },
    { name: "accent as UI on surface", fg: c.accent, bg: c.surface, min: 3 },
    { name: "input border on surface", fg: c.lineStrong, bg: c.surface, min: 3 },
    { name: "input border on surface-2", fg: c.lineStrong, bg: c.surface2, min: 3 },
    { name: "focus ring on surface", fg: c.focus, bg: c.surface, min: 3 },
    { name: "focus ring on surface-2", fg: c.focus, bg: c.surface2, min: 3 },
    { name: "focus ring on surface-3", fg: c.focus, bg: c.surface3, min: 3 },
    { name: "focus ring on brand", fg: "#FFFFFF", bg: c.brand, min: 3 },
  ];
  for (const shade of PRIMARY_SHADES) {
    if (shade >= 600) {
      pairs.push({
        name: `primary-${shade} on surface`,
        fg: primary[shade],
        bg: c.surface,
        min: 4.5,
      });
    }
    if (shade <= 200) {
      pairs.push({ name: `ink-1 on primary-${shade}`, fg: c.ink1, bg: primary[shade], min: 4.5 });
    }
  }
  for (const tone of TONES) {
    pairs.push({ name: `chip ${tone}`, fg: chip[tone].fg, bg: chip[tone].bg, min: 4.5 });
  }
  return pairs;
}

export function failingPairs(): ContrastPair[] {
  return contrastPairs().filter((p) => contrastRatio(p.fg, p.bg) < p.min);
}
