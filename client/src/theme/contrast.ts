/** WCAG 2.1 contrast helpers (relative luminance, ratio). Pure, no DOM. */

const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

export function isHexColor(value: unknown): value is string {
  return typeof value === "string" && HEX.test(value.trim());
}

/** "#abc" or "#aabbcc" -> [r, g, b] (0-255). Throws on anything else. */
export function hexToRgb(hex: string): [number, number, number] {
  const h = hex.trim();
  if (!isHexColor(h)) throw new Error(`Not a hex colour: ${hex}`);
  const full = h.length === 4 ? `#${h[1]}${h[1]}${h[2]}${h[2]}${h[3]}${h[3]}` : h;
  const n = parseInt(full.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function rgbToHex([r, g, b]: [number, number, number]): string {
  const part = (v: number) =>
    Math.max(0, Math.min(255, Math.round(v)))
      .toString(16)
      .padStart(2, "0");
  return `#${part(r)}${part(g)}${part(b)}`.toUpperCase();
}

export function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** Darken `hex` toward black in small steps until it reaches `min` contrast against `bg`. */
export function darkenToContrast(hex: string, bg: string, min: number): string {
  let rgb = hexToRgb(hex);
  for (let i = 0; i < 40 && contrastRatio(rgbToHex(rgb), bg) < min; i++) {
    rgb = [rgb[0] * 0.92, rgb[1] * 0.92, rgb[2] * 0.92];
  }
  return rgbToHex(rgb);
}

/** White or near-black, whichever reads better on `bg`. */
export function readableOn(bg: string, light = "#FFFFFF", dark = "#111827"): string {
  return contrastRatio(light, bg) >= contrastRatio(dark, bg) ? light : dark;
}
