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
import {
  useAnswerListItems,
  useSaveAnswerListItems,
  type ItemInput,
} from "@/api/hooks/masterLists";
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

/** What the server last held for this list, as far as this dialog knows (set once when it opens, then by its own saves). */
interface Base {
  id: string;
  /** `updatedAt` to send with a row edit. */
  rowStamp: string;
  /** `updatedAt` to send with an items replace. */
  itemsStamp: string;
  name: string;
  description: string;
  items: ItemInput[];
}

/**
 * Create or edit an answer list: name, description and the ordered items. The list row and its
 * items are two calls. Everything is compared with `base` (the state captured when the dialog
 * opened, then advanced by this dialog's own saves), so when the items call fails after the row was
 * saved, Save retries only what is still different, including a further edit of the name.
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
  const [base, setBase] = useState<Base | null>(null);
  const [rowWasSaved, setRowWasSaved] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName(row?.name ?? "");
    setDescription(row?.description ?? "");
    setItems(row ? [] : [blankItem()]);
    setNameError(null);
    setFormError(null);
    setBase(null);
    setRowWasSaved(false);
    setReady(!row);
  }, [open, row]);

  // Captured once: a later refetch of the items must not move the baseline (another user's change
  // would then be overwritten without a STALE_WRITE).
  useEffect(() => {
    if (open && row && !ready && loaded.data) {
      const list = loaded.data.items.map((i) => ({ id: i.id, label: i.label }));
      setBase({
        id: row.id,
        rowStamp: row.updatedAt,
        itemsStamp: loaded.data.updatedAt,
        name: row.name ?? "",
        description: row.description ?? "",
        items: list,
      });
      setItems(list.map((i) => ({ key: newItemKey(), ...i })));
      setReady(true);
    }
  }, [open, row, ready, loaded.data]);

  const problems = itemProblems(items);
  const pending = saveRow.isPending || saveItems.isPending;
  const canSave = ready && !pending;
  // Escape, the backdrop and Cancel do nothing while a save is running.
  const close = () => {
    if (!pending) onClose();
  };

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
      const bad = Object.keys(problems)[0];
      document
        .querySelector<HTMLElement>(`[data-item-key="${bad}"] input[aria-invalid="true"]`)
        ?.focus();
      return;
    }
    let cur = base;
    let rowSaved = rowWasSaved;
    try {
      const desc = description.trim();
      if (!cur || trimmed !== cur.name || desc !== cur.description) {
        const values = { name: trimmed, description: desc };
        const res = await saveRow.mutateAsync(
          cur ? { id: cur.id, expectedUpdatedAt: cur.rowStamp, values } : { values },
        );
        // The response is the newest state of the list, row and items alike.
        cur = {
          id: res.id,
          rowStamp: res.updatedAt,
          itemsStamp: res.updatedAt,
          name: trimmed,
          description: desc,
          items: cur?.items ?? [],
        };
        setBase(cur);
        setRowWasSaved(true);
        rowSaved = true;
      }
      if (!cur) return;
      const inputs = toInputs(items);
      if (itemsChanged(cur.items, items)) {
        try {
          const res = await saveItems.mutateAsync({
            listId: cur.id,
            items: inputs,
            expectedUpdatedAt: cur.itemsStamp,
          });
          setBase({
            ...cur,
            itemsStamp: res.updatedAt,
            rowStamp: res.updatedAt,
            items: res.items.map((i) => ({ id: i.id, label: i.label })),
          });
        } catch (e) {
          const err = normalizeError(e);
          const msgs = err.fieldErrors["items"];
          setFormError(
            `${rowSaved ? "The list was saved, but its items were not. " : ""}${
              msgs?.length ? msgs.join(" ") : err.detail || err.title
            }`,
          );
          return;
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
      onClose={close}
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
          <FieldShell
            label="Description"
            hint="Optional, one line. Helps form builders pick the right list."
          >
            {(a11y) => (
              <OutlinedInput
                id={a11y.id}
                value={description}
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
          <Button variant="text" disabled={pending} onClick={close}>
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
