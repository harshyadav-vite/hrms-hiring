import { darkenToContrast, isHexColor, readableOn } from "./contrast";
import { color, font } from "./tokens";

/** Company branding as returned by `/me` and the public company endpoints (CONTRACTS 8.1). */
export interface Branding {
  primary?: string;
  accent?: string;
  headingFont?: string;
  bodyFont?: string;
  logoUrl?: string;
}

const FONT_NAME = /^[A-Za-z0-9][A-Za-z0-9 -]{0,39}$/;
const OVERRIDDEN = [
  "--brand",
  "--on-brand",
  "--brand-text",
  "--accent",
  "--on-accent",
  "--accent-text",
  "--font-heading",
  "--font-body",
] as const;

function fontStack(name: string, fallback: string): string {
  // Only the self-hosted families are guaranteed to exist; anything else falls through the stack.
  return `"${name}", ${fallback}`;
}

/**
 * Apply a company's branding at runtime by overriding CSS variables on `root` (default <html>).
 * Invalid values are ignored. `--on-brand`/`--brand-text` and `--on-accent`/`--accent-text` are
 * derived so text stays readable whatever colour a company picks (accessibility guide, section 5).
 * Calling it with no branding restores the defaults.
 */
export function applyBranding(
  branding?: Branding | null,
  root: HTMLElement = document.documentElement,
): void {
  for (const name of OVERRIDDEN) root.style.removeProperty(name);
  if (!branding) return;

  if (isHexColor(branding.primary)) {
    const brand = branding.primary.trim();
    root.style.setProperty("--brand", brand);
    root.style.setProperty("--on-brand", readableOn(brand, color.onBrand, color.ink1));
    root.style.setProperty("--brand-text", darkenToContrast(brand, color.surface, 4.5));
  }
  if (isHexColor(branding.accent)) {
    const accent = branding.accent.trim();
    root.style.setProperty("--accent", accent);
    root.style.setProperty("--on-accent", readableOn(accent, color.onBrand, color.ink1));
    root.style.setProperty("--accent-text", darkenToContrast(accent, color.surface, 4.5));
  }
  if (branding.headingFont && FONT_NAME.test(branding.headingFont)) {
    root.style.setProperty("--font-heading", fontStack(branding.headingFont, font.heading));
  }
  if (branding.bodyFont && FONT_NAME.test(branding.bodyFont)) {
    root.style.setProperty("--font-body", fontStack(branding.bodyFont, font.body));
  }
}
