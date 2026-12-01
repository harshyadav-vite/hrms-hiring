import { Button, TextField } from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { useAddNote, useNotes, type ApplicationDetail } from "@/api/hooks/applications";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatDateTime } from "@/shared/utils/format";

const MAX_NOTE = 5000;

/** Internal notes: append-only (no edit, no delete), never shown to the candidate or in exports. */
export function NotesTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const fieldId = useId();
  const allowed = application.can.notes;
  const notes = useNotes(company, application.id, allowed);
  const add = useAddNote(company, application.id);
  const [body, setBody] = useState("");

  if (!allowed)
    return <p className="text-sm text-ink-3">Your role cannot see notes on this application.</p>;

  const submit = () => {
    const text = body.trim();
    if (!text || add.isPending) return;
    add.mutate(
      { body: text },
      {
        onSuccess: () => {
          setBody("");
          toast.success("Note added");
        },
        onError: (e) => toastApiError(e, "The note could not be added."),
      },
    );
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <TextField
          id={fieldId}
          label="Add a note"
          multiline
          minRows={3}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          onKeyDown={onCtrlEnter(submit)}
          slotProps={{ htmlInput: { maxLength: MAX_NOTE } }}
        />
        <div className="flex items-center justify-between">
          <span className="text-xs text-ink-3">
            Internal only. Notes cannot be edited or deleted. Ctrl+Enter adds the note.
          </span>
          <Button
            variant="contained"
            size="small"
            disabled={!body.trim() || add.isPending}
            onClick={submit}
          >
            Add note
          </Button>
        </div>
      </div>
      {notes.isLoading ? <p className="text-sm text-ink-3">Loading notes…</p> : null}
      {notes.isError ? <p role="alert">The notes could not be loaded.</p> : null}
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {(notes.data ?? []).map((n) => (
          <li key={n.id} className="rounded border border-line p-2">
            <p className="m-0 whitespace-pre-wrap text-sm">{n.body}</p>
            <p className="m-0 mt-1 text-xs text-ink-3">
              {n.author.name} · {formatDateTime(n.createdAt)}
            </p>
          </li>
        ))}
      </ul>
      {notes.data?.length === 0 ? <p className="text-sm text-ink-3">No notes yet.</p> : null}
    </div>
  );
}
