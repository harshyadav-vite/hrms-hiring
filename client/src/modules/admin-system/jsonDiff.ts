// Turns an event payload (a JSON string) into what the side panel shows. The text is only ever
// rendered as text inside <pre>/<td>, never as HTML.

export interface DiffRow {
  field: string;
  before: string;
  after: string;
}

export interface ParsedPayload {
  /** Pretty-printed JSON of the whole payload (monospace panel). */
  pretty: string;
  /** Per-field before/after when the payload has `before` and `after` objects; else empty. */
  diff: DiffRow[];
  /** Set when the text was not valid JSON (it is shown as is). */
  invalid: boolean;
}

function show(value: unknown): string {
  if (value === undefined) return "—";
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parsePayload(text: string): ParsedPayload {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return { pretty: text, diff: [], invalid: true };
  }
  const pretty = JSON.stringify(data, null, 2);
  const diff: DiffRow[] = [];
  if (isRecord(data) && isRecord(data.before) && isRecord(data.after)) {
    const fields = [...new Set([...Object.keys(data.before), ...Object.keys(data.after)])].sort();
    for (const field of fields) {
      const before = show(data.before[field]);
      const after = show(data.after[field]);
      if (before !== after) diff.push({ field, before, after });
    }
  }
  return { pretty, diff, invalid: false };
}
