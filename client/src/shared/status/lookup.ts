import { STATUS_MAPS, type StatusKind, type StatusLook } from "./maps";

/** "NOT_qualified" -> "Not qualified": first letter upper, underscores and dashes to spaces, rest lower. */
export function sentenceCase(value: string): string {
  const text = value.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

const warned = new Set<string>();

export interface LookOptions {
  /** Replaces the label (custom stages bring the company's own name). */
  label?: string;
}

/** True when `value` is a value the map for `kind` knows (a `custom:*` stage counts as known). */
export function isKnownStatus(kind: StatusKind, value: string): boolean {
  if (kind === "application" && value.startsWith("custom:")) return true;
  return Object.prototype.hasOwnProperty.call(STATUS_MAPS[kind], value);
}

/**
 * The tone and label of one status. An unknown value is a neutral chip with a sentence-case label
 * (and a console warning in development), never blank and never a raw code in capitals.
 */
export function statusLook(kind: StatusKind, value: string, options: LookOptions = {}): StatusLook {
  const text = value ?? "";
  let found: StatusLook;
  if (kind === "application" && text.startsWith("custom:")) {
    found = { tone: "info", label: options.label?.trim() || "Custom stage" };
  } else if (Object.prototype.hasOwnProperty.call(STATUS_MAPS[kind], text)) {
    found = (STATUS_MAPS[kind] as Record<string, StatusLook>)[text] as StatusLook;
  } else {
    if (import.meta.env.DEV) {
      const key = `${kind}:${text}`;
      if (!warned.has(key)) {
        warned.add(key);
        console.warn(`[status] unknown ${kind} value "${text}"; showing a neutral chip`);
      }
    }
    found = { tone: "neutral", label: sentenceCase(text) || "None" };
  }
  const label = options.label?.trim();
  return label ? { tone: found.tone, label } : found;
}

/** The staff label alone (for plain text, filter options, exports). */
export function statusLabel(kind: StatusKind, value: string, options: LookOptions = {}): string {
  return statusLook(kind, value, options).label;
}

/** `{ value, label }` options for a filter select, in the map's order. */
export function statusOptions(kind: StatusKind): { value: string; label: string }[] {
  return Object.entries(STATUS_MAPS[kind]).map(([value, l]) => ({
    value,
    label: (l as StatusLook).label,
  }));
}
