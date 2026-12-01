import type { MergeField } from "@/api/hooks/messages";

// Small text edits for the template body box (no rich editor library): wrap the selection in a tag,
// or insert a merge field at the caret. Pure functions, so they are easy to test.

export interface Edit {
  text: string;
  /** Selection to restore after the edit. */
  start: number;
  end: number;
}

export function wrapSelection(
  text: string,
  start: number,
  end: number,
  open: string,
  close: string,
  placeholder: string,
): Edit {
  const selected = text.slice(start, end) || placeholder;
  const next = text.slice(0, start) + open + selected + close + text.slice(end);
  return { text: next, start: start + open.length, end: start + open.length + selected.length };
}

export function insertAt(text: string, start: number, end: number, snippet: string): Edit {
  const next = text.slice(0, start) + snippet + text.slice(end);
  const caret = start + snippet.length;
  return { text: next, start: caret, end: caret };
}

/** What the picker inserts: `{{ key }}`, or a ready-made loop for a list field. */
export function mergeSnippet(field: MergeField): string {
  if (field.kind !== "list") return `{{ ${field.key} }}`;
  const row =
    field.itemKeys && field.itemKeys.length > 0
      ? field.itemKeys.map((k, i) =>
          i === 0 ? `<strong>{{ item.${k} }}</strong>` : `{{ item.${k} }}`,
        )
      : ["{{ item }}"];
  const text = field.itemKeys && field.itemKeys.length > 1 ? row.join(": ") : (row[0] ?? "");
  return `<ul>{% for item in ${field.key} %}<li>${text}</li>{% endfor %}</ul>`;
}

export type Format = "bold" | "italic" | "bullets" | "paragraph" | "link";

export function applyFormat(text: string, start: number, end: number, format: Format): Edit {
  switch (format) {
    case "bold":
      return wrapSelection(text, start, end, "<strong>", "</strong>", "bold text");
    case "italic":
      return wrapSelection(text, start, end, "<em>", "</em>", "italic text");
    case "bullets":
      return wrapSelection(text, start, end, "<ul><li>", "</li></ul>", "item");
    case "paragraph":
      return wrapSelection(text, start, end, "<p>", "</p>", "Write here");
    case "link":
      return wrapSelection(text, start, end, '<a href="https://">', "</a>", "link text");
  }
}
