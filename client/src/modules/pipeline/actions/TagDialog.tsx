import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from "@mui/material";
import { useId, useRef, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError, useIdempotentMutation } from "@/api/errors";
import { bulkTag, useAddTag, useTagOptions, type ApplicationRow } from "@/api/hooks/applications";
import { selectionBody, type BulkResult, type Selection } from "@/shared/components/bulk";
import { onCtrlEnter } from "@/shared/layout/shortcuts";

interface Props {
  company: string;
  rows: ApplicationRow[];
  selection?: Selection;
  onDone(result?: BulkResult): void;
  onClose(): void;
}

const MAX_TAG = 60;

/** Add one company tag to one application or to every ticked row. Existing tags are suggested. */
export function TagDialog({ company, rows, selection, onDone, onClose }: Props) {
  const titleId = useId();
  const focusRef = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
  const inputId = useId();
  const listId = useId();
  const first = rows[0];
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const options = useTagOptions(company, name.trim());
  const single = useAddTag(company, first?.id ?? "");
  const many = useIdempotentMutation<{ name: string }, BulkResult>({
    mutationFn: (v, ctx) =>
      bulkTag(company, selectionBody(selection as Selection), v.name, ctx.idempotencyKey),
  });
  const count = selection ? (selection.mode === "ids" ? selection.ids.length : selection.count) : 1;

  const submit = async () => {
    const clean = name.trim().replace(/\s+/g, " ");
    if (!clean) return setError("Enter a tag.");
    if (clean.length > MAX_TAG) return setError(`Use ${MAX_TAG} characters or fewer.`);
    setError(null);
    try {
      if (selection) {
        onDone(await many.mutateAsync({ name: clean }));
      } else {
        await single.mutateAsync({ name: clean });
        toast.success(`Tagged ${first?.number ?? ""} "${clean}"`);
        onDone();
      }
    } catch (e) {
      if (selection) toastApiError(e, "The bulk tag failed.");
      else setError(normalizeError(e).detail || "The tag could not be added.");
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      slotProps={{ transition: { onEntered: () => focusRef.current?.focus() } }}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>
        {selection ? `Tag ${count} ${count === 1 ? "application" : "applications"}` : "Add a tag"}
      </DialogTitle>
      <DialogContent className="flex flex-col gap-2">
        {error ? <Alert severity="error">{error}</Alert> : null}
        <TextField
          id={inputId}
          label="Tag"
          inputRef={focusRef}
          autoComplete="off"
          value={name}
          onChange={(e) => setName(e.target.value)}
          slotProps={{ htmlInput: { list: listId, maxLength: MAX_TAG } }}
        />
        <datalist id={listId}>
          {(options.data ?? []).map((t) => (
            <option key={t.id} value={t.name}>
              {t.name}
            </option>
          ))}
        </datalist>
        <p className="m-0 text-xs text-ink-3">Tags are shared by everyone in this company.</p>
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button
          variant="contained"
          disabled={single.isPending || many.isPending}
          onClick={() => void submit()}
        >
          Add tag
        </Button>
      </DialogActions>
    </Dialog>
  );
}
