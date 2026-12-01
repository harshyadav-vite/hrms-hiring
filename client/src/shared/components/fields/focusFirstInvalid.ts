import type { FieldErrors, FieldValues, Path, UseFormSetFocus } from "react-hook-form";

function firstErrorPath(errors: unknown, prefix = ""): string | null {
  if (!errors || typeof errors !== "object") return null;
  for (const [key, value] of Object.entries(errors)) {
    if (value && typeof value === "object" && "message" in value && "type" in value)
      return prefix + key;
    const nested = firstErrorPath(value, `${prefix}${key}.`);
    if (nested) return nested;
  }
  return null;
}

/**
 * After a failed submit, put focus on the first invalid field (accessibility guide, section 7):
 * `handleSubmit(onValid, (errors) => focusFirstInvalid(errors, form.setFocus))`.
 * Without `setFocus` (or when the field has no ref) it falls back to the first `aria-invalid` control.
 */
export function focusFirstInvalid<T extends FieldValues>(
  errors?: FieldErrors<T>,
  setFocus?: UseFormSetFocus<T>,
  root: ParentNode = document,
): void {
  const path = errors ? firstErrorPath(errors) : null;
  if (path && setFocus) {
    try {
      setFocus(path as Path<T>);
      return;
    } catch {
      /* fall through to the DOM */
    }
  }
  // Errors render on the next frame, so look for the marked control then.
  requestAnimationFrame(() => root.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus());
}
