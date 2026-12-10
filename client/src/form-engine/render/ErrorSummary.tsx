import { forwardRef, type RefObject } from "react";

export interface SummaryItem {
  questionId: string;
  fieldId: string;
  label: string;
  message: string;
}

const FOCUSABLE = "input:not([type=hidden]):not([hidden]),select,textarea,button:not([disabled])";

/**
 * The control to focus inside a field wrapper (or the element itself when it is a control). The hidden
 * <input type=file> behind a "Choose file" button is skipped: it cannot take focus, so the visible
 * button (which carries the aria-describedby and aria-invalid) is the target.
 */
export function focusTarget(el: Element | null): HTMLElement | null {
  if (!el) return null;
  if (el.matches(FOCUSABLE)) return el as HTMLElement;
  return el.querySelector<HTMLElement>(FOCUSABLE);
}

/** Focus the control for a field id; groups (radios, checkboxes) focus their first input. */
export function focusField(root: ParentNode, fieldId: string): void {
  const el = root.querySelector<HTMLElement>(`[id="${CSS.escape(fieldId)}"]`);
  if (!el) return;
  const target = focusTarget(el);
  (target ?? el).focus();
  (target ?? el).scrollIntoView?.({ block: "center" });
}

/**
 * "There is a problem" box at the top of a page or step with a link to every invalid field
 * (WCAG 3.3.1, 3.3.3). It is a labelled region that screen readers announce when it appears.
 */
export const ErrorSummary = forwardRef<
  HTMLDivElement,
  { items: SummaryItem[]; root: RefObject<HTMLElement | null> }
>(function ErrorSummary({ items, root }, ref) {
  if (items.length === 0) return null;
  return (
    <div
      ref={ref}
      role="alert"
      tabIndex={-1}
      className="rounded-ui border border-danger bg-surface p-3 text-sm"
    >
      <h2 className="m-0 mb-1 text-base font-semibold text-danger">
        There {items.length === 1 ? "is 1 problem" : `are ${items.length} problems`} with your
        answers
      </h2>
      <ul className="m-0 flex list-disc flex-col gap-1 pl-5">
        {items.map((it) => (
          <li key={it.questionId}>
            <a
              href={`#${it.fieldId}`}
              className="text-danger underline"
              onClick={(e) => {
                e.preventDefault();
                if (root.current) focusField(root.current, it.fieldId);
              }}
            >
              {it.label}: {it.message}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
});
