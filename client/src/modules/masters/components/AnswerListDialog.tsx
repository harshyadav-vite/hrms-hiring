import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  OutlinedInput,
} from "@mui/material";
import { useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import { useAnswerListItems, useSaveAnswerListItems } from "@/api/hooks/masterLists";
import { useSaveMaster, type MasterKindConfig, type MasterRow } from "@/api/hooks/masters";
import { FieldShell } from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import {
  blankItem,
  itemProblems,
  itemsChanged,
  newItemKey,
  toInputs,
  type DraftItem,
} from "../answerListModel";
import { AnswerListItemsEditor } from "./AnswerListItemsEditor";

const NAME_MAX = 120;
const DESCRIPTION_MAX = 300;

export interface AnswerListDialogProps {
  company: string;
  config: MasterKindConfig;
  /** Present = edit this list; absent = create. */
  row?: MasterRow | undefined;
  open: boolean;
  onClose(): void;
}

/**
 * Create or edit an answer list: name, description and the ordered items. The list row and its
 * items are two calls; when the items call fails after the list was saved, the dialog stays open
 * on the saved list so Save retries only the items.
 */
export function AnswerListDialog({ company, config, row, open, onClose }: AnswerListDialogProps) {
  const titleId = useId();
  const nameId = useId();
  const saveRow = useSaveMaster(company, config.kind);
  const saveItems = useSaveAnswerListItems(company);
  const loaded = useAnswerListItems(company, open ? row?.id : undefined);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [items, setItems] = useState<DraftItem[]>([]);
  const [nameError, setNameError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  // The list as last saved by this dialog (after a create, or a save whose items step failed).
  const [saved, setSaved] = useState<{ id: string; updatedAt: string } | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName(row?.name ?? "");
    setDescription(row?.description ?? "");
    setItems(row ? [] : [blankItem()]);
    setNameError(null);
    setFormError(null);
    setSaved(null);
    setReady(!row);
  }, [open, row]);

  useEffect(() => {
    if (open && row && !ready && loaded.data) {
      setItems(loaded.data.items.map((i) => ({ key: newItemKey(), id: i.id, label: i.label })));
      setReady(true);
    }
  }, [open, row, ready, loaded.data]);

  const problems = itemProblems(items);
  const pending = saveRow.isPending || saveItems.isPending;
  const canSave = ready && !pending;

  const submit = async () => {
    if (!canSave) return;
    setFormError(null);
    setNameError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setNameError("Enter the name");
      document.getElementById(nameId)?.focus();
      return;
    }
    if (Object.keys(problems).length > 0) {
      setFormError("Fix the items marked in red first.");
      return;
    }
    let target =
      saved ?? (row ? { id: row.id, updatedAt: loaded.data?.updatedAt ?? row.updatedAt } : null);
    try {
      const rowChanged =
        !row || trimmed !== row.name || description.trim() !== (row.description ?? "");
      if (!saved && rowChanged) {
        const values = { name: trimmed, description: description.trim() };
        const res = await saveRow.mutateAsync(
          row ? { id: row.id, expectedUpdatedAt: row.updatedAt, values } : { values },
        );
        target = { id: res.id, updatedAt: res.updatedAt };
        setSaved(target);
      }
      if (!target) return;
      const inputs = toInputs(items);
      const before = loaded.data?.items.map((i) => ({ id: i.id, label: i.label })) ?? [];
      if (inputs.length > 0 || before.length > 0) {
        if (!row || saved || itemsChanged(before, items)) {
          try {
            await saveItems.mutateAsync({
              listId: target.id,
              items: inputs,
              expectedUpdatedAt: target.updatedAt,
            });
          } catch (e) {
            const err = normalizeError(e);
            const msgs = err.fieldErrors["items"];
            setFormError(
              `${!row && target ? "The list was saved, but its items were not. " : ""}${
                msgs?.length ? msgs.join(" ") : err.detail || err.title
              }`,
            );
            return;
          }
        }
      }
      toast.success(row ? `Saved ${config.singular}` : `Added ${config.singular}`);
      onClose();
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "STALE_WRITE") {
        setFormError(
          "Someone else changed this list while you were editing. Close this window, reopen it and try again.",
        );
      } else if (error.fieldErrors["name"]?.length) {
        setNameError(error.fieldErrors["name"].join(" "));
        document.getElementById(nameId)?.focus();
      } else if (error.fieldErrors["description"]?.length) {
        setFormError(error.fieldErrors["description"].join(" "));
      } else {
        setFormError(error.detail || error.title);
      }
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => document.getElementById(nameId)?.focus() } }}
    >
      <DialogTitle id={titleId}>{row ? "Edit answer list" : "New answer list"}</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          {row && loaded.isError ? (
            <Alert severity="error" role="alert">
              The items could not be loaded. Close this window and try again.
            </Alert>
          ) : null}
          <FieldShell label="Name" id={nameId} required error={nameError ?? undefined}>
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={name}
                autoComplete="off"
                fullWidth
                error={Boolean(nameError)}
                onChange={(e) => setName(e.target.value)}
                inputProps={{
                  maxLength: NAME_MAX,
                  "aria-describedby": a11y["aria-describedby"],
                  "aria-invalid": a11y["aria-invalid"],
                  "aria-required": a11y["aria-required"],
                }}
              />
            )}
          </FieldShell>
          <FieldShell label="Description" hint="Optional. Helps form builders pick the right list.">
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={description}
                multiline
                rows={2}
                fullWidth
                onChange={(e) => setDescription(e.target.value)}
                inputProps={{
                  maxLength: DESCRIPTION_MAX,
                  "aria-describedby": a11y["aria-describedby"],
                }}
              />
            )}
          </FieldShell>
          {ready ? (
            <AnswerListItemsEditor items={items} onChange={setItems} disabled={pending} />
          ) : (
            <p className="m-0 text-sm text-ink-3" role="status">
              Loading items…
            </p>
          )}
        </DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={!canSave}>
            {pending ? "Saving…" : "Save"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
