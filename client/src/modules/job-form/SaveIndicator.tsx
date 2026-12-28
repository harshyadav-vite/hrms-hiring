import { Alert, Button } from "@mui/material";
import type { ApiError } from "@/api/errors";
import type { SaveStatus } from "./useAutosave";

const TEXT: Record<SaveStatus, string> = {
  idle: "",
  dirty: "Unsaved changes",
  saving: "Saving…",
  saved: "Saved",
  stale: "Changed by someone else",
  error: "Could not save",
};

/** The small "saved" line of a builder tab, announced politely; stale and failed saves get an alert. */
export function SaveIndicator({
  status,
  error,
  onRetry,
  onReload,
}: {
  status: SaveStatus;
  error: ApiError | null;
  onRetry: () => void;
  onReload: () => void;
}) {
  return (
    <div className="flex flex-col gap-2">
      <span role="status" aria-live="polite" className="text-sm text-ink-3">
        {TEXT[status]}
      </span>
      {status === "stale" ? (
        <Alert
          severity="warning"
          action={
            <Button color="inherit" size="small" onClick={onReload}>
              Reload
            </Button>
          }
        >
          This was changed by someone else while you were editing. Reload to see the latest version;
          the edits you made since are not saved.
        </Alert>
      ) : null}
      {status === "error" ? (
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={onRetry}>
              Try again
            </Button>
          }
        >
          {error?.detail || error?.title || "Your changes could not be saved."}
          {firstFieldError(error)}
        </Alert>
      ) : null}
    </div>
  );
}

function firstFieldError(error: ApiError | null): string {
  if (!error) return "";
  const first = Object.values(error.fieldErrors).flat()[0];
  return first ? ` ${first}` : "";
}
