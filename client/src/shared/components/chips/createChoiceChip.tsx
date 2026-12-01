import type { ComponentType } from "react";
import type { Tone } from "@/theme/tokens";

export type { Tone };

export interface ChipOption {
  label: string;
  tone: Tone;
}

/** "interview_scheduled" -> "Interview Scheduled". */
export function titleCase(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** A coloured pill with a text label. Colour is never the only signal (accessibility guide, section 5). */
export function ToneChip({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span
      data-tone={tone}
      className="inline-flex h-5 items-center whitespace-nowrap rounded-full px-2 text-xs font-semibold"
      style={{ background: `var(--chip-${tone}-bg)`, color: `var(--chip-${tone}-fg)` }}
    >
      {label}
    </span>
  );
}

/**
 * Typed enum -> chip. Each concrete chip is a one-liner:
 * `export const StageChip = createChoiceChip("stage", { applied: { label: "Applied", tone: "neutral" }, ... })`.
 * A value the map does not know warns once in development and shows a neutral, title-cased chip, so a
 * new server value never renders blank.
 */
export function createChoiceChip<V extends string>(
  field: string,
  options: Record<V, ChipOption>,
): ComponentType<{ value: V | string }> {
  const warned = new Set<string>();
  function ChoiceChip({ value }: { value: V | string }) {
    const known = Object.prototype.hasOwnProperty.call(options, value);
    if (known) {
      const option = options[value as V];
      return <ToneChip tone={option.tone} label={option.label} />;
    }
    if (import.meta.env.DEV && !warned.has(value)) {
      warned.add(value);
      console.warn(`[createChoiceChip] unknown ${field} value "${value}"; showing a neutral chip`);
    }
    return <ToneChip tone="neutral" label={titleCase(value) || "None"} />;
  }
  ChoiceChip.displayName = `${titleCase(field).replace(/ /g, "")}Chip`;
  return ChoiceChip;
}
