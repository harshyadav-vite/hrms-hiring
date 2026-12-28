import { EMPTY, formatTime, type DateInput } from "@/shared/utils/format";

export type SaveState = "idle" | "saving" | "saved" | "unsaved" | "error";

export interface SaveIndicatorProps {
  state: SaveState;
  /** When the last save finished (an instant); shown as "Saved at 02:30 PM". */
  savedAt?: DateInput;
  /** With `state="error"`: shows a "Try again" button. */
  onRetry?: () => void;
}

const COLOUR: Record<SaveState, string> = {
  idle: "text-ink-3",
  saving: "text-ink-3",
  saved: "text-ink-3",
  unsaved: "text-ink-2",
  error: "text-danger",
};

/** The one wording for every save and autosave state. A polite live region, so it is announced. */
export function SaveIndicator({ state, savedAt, onRetry }: SaveIndicatorProps) {
  let text = "";
  if (state === "saving") text = "Saving…";
  else if (state === "saved") {
    const time = savedAt ? formatTime(savedAt) : "";
    text = time && time !== EMPTY ? `Saved at ${time}` : "Saved";
  } else if (state === "unsaved") text = "Unsaved changes";
  else if (state === "error") text = "Could not save";

  return (
    <p role="status" aria-live="polite" className={`m-0 text-xs ${COLOUR[state]}`}>
      {text}
      {state === "error" && onRetry ? (
        <>
          {" "}
          <button
            type="button"
            onClick={onRetry}
            className="cursor-pointer border-0 bg-transparent p-0 font-[inherit] text-[length:inherit] text-brand-text underline"
          >
            Try again
          </button>
        </>
      ) : null}
    </p>
  );
}
