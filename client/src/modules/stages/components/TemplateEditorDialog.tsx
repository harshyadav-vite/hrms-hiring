import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import {
  Alert,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
} from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import {
  useAllStages,
  useCreateTemplate,
  useUpdateTemplate,
  type TemplateRow,
} from "@/api/hooks/stages";
import { Icon, IconAction } from "@/shared/components/feedback";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { TEMPLATE_NAME_MAX } from "../schemas";
import {
  addEntry,
  entryLabel,
  isCustom,
  moveEntry,
  removeEntry,
  sameEntries,
  validateEntries,
} from "../templateModel";

const START: string[] = ["applied", "screening", "shortlisted"];

interface RowProps {
  id: string;
  index: number;
  last: number;
  label: string;
  custom: boolean;
  active: boolean;
  onMove(to: number): void;
  onRemove(): void;
}

function Row({ id, index, last, label, custom, active, onMove, onRemove }: RowProps) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id });
  return (
    <li
      ref={setNodeRef}
      style={{
        transform: transform ? `translate3d(${transform.x}px, ${transform.y}px, 0)` : undefined,
        transition,
      }}
      className={`flex items-center gap-2 rounded border border-line bg-surface px-2 py-1.5 ${
        isDragging ? "opacity-70 shadow" : ""
      }`}
    >
      <button
        type="button"
        ref={setActivatorNodeRef}
        {...attributes}
        {...listeners}
        aria-label={`Reorder ${label}. Press space to pick up, arrow keys to move, space to drop.`}
        className="cursor-grab rounded p-1 text-ink-3 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-focus"
      >
        <Icon name="ChevronsUpDown" size={14} decorative />
      </button>
      <span className="w-6 text-right text-xs text-ink-3" aria-hidden="true">
        {index + 1}
      </span>
      <span className="flex-1 font-medium">{label}</span>
      <span className="rounded-ui bg-surface-3 px-1.5 text-xs font-semibold text-ink-2">
        {custom ? (active ? "Custom" : "Custom, switched off") : "Core"}
      </span>
      <IconAction
        icon="ArrowUp"
        label={`Move ${label} up`}
        iconSize={14}
        disabled={index === 0}
        onClick={() => onMove(index - 1)}
      />
      <IconAction
        icon="ArrowDown"
        label={`Move ${label} down`}
        iconSize={14}
        disabled={index === last}
        onClick={() => onMove(index + 1)}
      />
      {custom ? (
        <IconAction
          icon="Trash2"
          label={`Remove ${label} from this template`}
          iconSize={14}
          onClick={onRemove}
        />
      ) : (
        <span className="w-8" aria-hidden="true" />
      )}
    </li>
  );
}

export interface TemplateEditorDialogProps {
  company: string;
  /** Present = edit; absent = create. */
  template?: TemplateRow | undefined;
  open: boolean;
  onClose(): void;
}

/**
 * Template editor (H01): a sortable list of Applied, Screening, Shortlisted and custom stages.
 * Keyboard: focus the grip, Space to pick up, arrows to move, Space to drop (dnd-kit); each row also
 * has Move up / Move down buttons. The rules are checked live; Save is off while any is broken.
 */
export function TemplateEditorDialog({
  company,
  template,
  open,
  onClose,
}: TemplateEditorDialogProps) {
  const titleId = useId();
  const nameId = useId();
  const stages = useAllStages(company, open);
  const create = useCreateTemplate(company);
  const update = useUpdateTemplate(company);
  const [name, setName] = useState("");
  const [entries, setEntries] = useState<string[]>(START);
  const [isDefault, setIsDefault] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");

  useEffect(() => {
    if (open) {
      setName(template?.name ?? "");
      setEntries(template ? template.entries : START);
      setIsDefault(template?.isDefault ?? false);
      setServerError(null);
      setNameError(null);
    }
  }, [open, template]);

  const names = useMemo(
    () => Object.fromEntries((stages.data ?? []).map((s) => [s.key, s.name])),
    [stages.data],
  );
  const activeKeys = useMemo(
    () => new Set((stages.data ?? []).filter((s) => s.active).map((s) => s.key)),
    [stages.data],
  );
  const addable = (stages.data ?? []).filter((s) => s.active && !entries.includes(s.key));
  const problems = validateEntries(entries);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const pending = create.isPending || update.isPending;
  const unchanged =
    template !== undefined &&
    name.trim() === template.name &&
    sameEntries(entries, template.entries) &&
    isDefault === template.isDefault;

  const move = (from: number, to: number) => {
    const next = moveEntry(entries, from, to);
    setEntries(next);
    const key = entries[from];
    if (key !== undefined) {
      setAnnounce(
        `${entryLabel(key, names)} moved to position ${next.indexOf(key) + 1} of ${next.length}.`,
      );
    }
  };

  const onDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    move(entries.indexOf(String(active.id)), entries.indexOf(String(over.id)));
  };

  const save = async () => {
    setServerError(null);
    setNameError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setNameError("Enter a name for the template");
      document.getElementById(nameId)?.focus();
      return;
    }
    if (problems.length > 0) return;
    try {
      if (template) {
        await update.mutateAsync({
          id: template.id,
          expectedUpdatedAt: template.updatedAt,
          name: trimmed,
          entries,
          ...(template.isDefault ? {} : { isDefault }),
        });
        toast.success("Saved template");
      } else {
        await create.mutateAsync({ name: trimmed, entries, isDefault });
        toast.success("Added template");
      }
      onClose();
    } catch (e) {
      const error = normalizeError(e);
      if (error.code === "STALE_WRITE") {
        setServerError(
          "Someone else changed this template while you were editing. Close this window, reopen it and try again.",
        );
      } else if (error.fieldErrors["name"]?.length) {
        setNameError(error.fieldErrors["name"].join(" "));
      } else {
        setServerError(error.fieldErrors["entries"]?.join(" ") || error.detail || error.title);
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
      onKeyDown={onCtrlEnter(() => void save())}
    >
      <DialogTitle id={titleId}>
        {template ? "Edit stage template" : "New stage template"}
      </DialogTitle>
      <DialogContent className="flex flex-col gap-3">
        {serverError ? (
          <Alert severity="error" role="alert">
            {serverError}
          </Alert>
        ) : null}
        <div className="flex flex-col gap-1">
          <label htmlFor={nameId} className="flex flex-col gap-1 text-sm font-medium">
            Template name *
            <input
              aria-label="Template name"
              value={name}
              maxLength={TEMPLATE_NAME_MAX}
              autoComplete="off"
              required
              aria-required="true"
              aria-invalid={nameError ? true : undefined}
              aria-describedby={nameError ? `${nameId}-err` : undefined}
              onChange={(e) => setName(e.target.value)}
              className="h-9 rounded-ui border border-line-strong bg-surface px-2 font-normal focus-visible:outline-2 focus-visible:outline-focus"
            />
          </label>
          {nameError ? (
            <p id={`${nameId}-err`} className="m-0 text-sm text-danger">
              {nameError}
            </p>
          ) : null}
        </div>
        <p className="m-0 text-sm text-ink-3">
          Applied, Screening and Shortlisted keep this order. Place your own stages anywhere after
          Applied. Interview, Documents, Offer and Hired always follow.
        </p>
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={entries} strategy={verticalListSortingStrategy}>
            <ol
              aria-label="Stages in this template"
              className="m-0 flex list-none flex-col gap-1 p-0"
            >
              {entries.map((key, index) => (
                <Row
                  key={key}
                  id={key}
                  index={index}
                  last={entries.length - 1}
                  label={entryLabel(key, names)}
                  custom={isCustom(key)}
                  active={!isCustom(key) || activeKeys.has(key)}
                  onMove={(to) => move(index, to)}
                  onRemove={() => setEntries(removeEntry(entries, key))}
                />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
        <div role="status" aria-live="polite" className="sr-only">
          {announce}
        </div>
        {problems.length > 0 ? (
          <Alert severity="warning" role="alert">
            <ul className="m-0 list-disc pl-4">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </Alert>
        ) : null}
        <label htmlFor={`${titleId}-add`} className="flex items-center gap-2 text-sm font-medium">
          Add a custom stage
          <select
            id={`${titleId}-add`}
            value=""
            disabled={addable.length === 0}
            onChange={(e) => e.target.value && setEntries(addEntry(entries, e.target.value))}
            className="h-9 rounded-ui border border-line-strong bg-surface px-2 font-normal"
          >
            <option value="">
              {addable.length === 0 ? "No stage left to add" : "Choose a stage…"}
            </option>
            {addable.map((s) => (
              <option key={s.id} value={s.key}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <FormControlLabel
          control={
            <Checkbox
              checked={isDefault}
              disabled={template?.isDefault === true}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
          }
          label={
            template?.isDefault
              ? "This is the default template (make another one the default to change it)"
              : "Use as the default template for jobs that do not pick one"
          }
        />
      </DialogContent>
      <DialogActions>
        <Button variant="text" onClick={onClose}>
          Cancel
        </Button>
        <Button
          variant="contained"
          onClick={() => void save()}
          disabled={pending || problems.length > 0 || unchanged}
        >
          {pending ? "Saving…" : "Save"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
