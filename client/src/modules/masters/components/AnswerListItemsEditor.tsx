import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type Announcements,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { Button } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { MASTER_LIMITS } from "@/api/hooks/masterLists";
import { Icon, IconAction } from "@/shared/components/feedback";
import { blankItem, itemProblems, moveItem, type DraftItem } from "../answerListModel";

interface RowProps {
  item: DraftItem;
  index: number;
  last: number;
  problem: string | undefined;
  disabled: boolean;
  onLabel(label: string): void;
  onMove(to: number): void;
  onRemove(): void;
  onEnter(): void;
  registerInput(el: HTMLInputElement | null): void;
}

function Row({
  item,
  index,
  last,
  problem,
  disabled,
  onLabel,
  onMove,
  onRemove,
  onEnter,
  registerInput,
}: RowProps) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: item.key, disabled });
  const position = index + 1;
  const errorId = `${item.key}-err`;
  return (
    <li
      ref={setNodeRef}
      data-item-key={item.key}
      style={{
        transform: transform ? `translate3d(${transform.x}px, ${transform.y}px, 0)` : undefined,
        transition,
      }}
      className={`flex flex-col gap-0.5 rounded border border-line bg-surface px-2 py-1.5 ${
        isDragging ? "opacity-70 shadow" : ""
      }`}
    >
      <div className="flex items-center gap-1">
        <button
          type="button"
          ref={setActivatorNodeRef}
          {...attributes}
          {...listeners}
          disabled={disabled}
          aria-label={`Reorder item ${position}. Press space to pick up, arrow keys to move, space to drop.`}
          className="cursor-grab rounded p-1 text-ink-3 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-focus"
        >
          <Icon name="ChevronsUpDown" size={14} decorative />
        </button>
        <span className="w-6 text-right text-xs text-ink-3" aria-hidden="true">
          {position}
        </span>
        <input
          ref={registerInput}
          aria-label={`Item ${position}`}
          value={item.label}
          disabled={disabled}
          maxLength={MASTER_LIMITS.answerListItemLabel}
          autoComplete="off"
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? errorId : undefined}
          onChange={(e) => onLabel(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
              e.preventDefault();
              onEnter();
            }
          }}
          className="h-8 min-w-0 flex-1 rounded-ui border border-line-strong bg-surface px-2 focus-visible:outline-2 focus-visible:outline-focus"
        />
        <span data-move="up" className="inline-flex">
          <IconAction
            icon="ArrowUp"
            label={`Move item ${position} up`}
            iconSize={14}
            disabled={disabled || index === 0}
            onClick={() => onMove(index - 1)}
          />
        </span>
        <span data-move="down" className="inline-flex">
          <IconAction
            icon="ArrowDown"
            label={`Move item ${position} down`}
            iconSize={14}
            disabled={disabled || index === last}
            onClick={() => onMove(index + 1)}
          />
        </span>
        <IconAction
          icon="Trash2"
          label={`Remove item ${position}`}
          iconSize={14}
          disabled={disabled}
          onClick={onRemove}
        />
      </div>
      {problem ? (
        <p id={errorId} className="m-0 pl-14 text-sm text-danger">
          {problem}
        </p>
      ) : null}
    </li>
  );
}

export interface AnswerListItemsEditorProps {
  items: DraftItem[];
  onChange(items: DraftItem[]): void;
  disabled?: boolean;
}

/**
 * The ordered options of an answer list: add, rename, remove, and reorder by dragging or from the
 * keyboard (focus the grip, Space to pick up, arrows to move, Space to drop; or the Move up / Move
 * down buttons). Enter in an item adds the next one. At most 100 items.
 */
export function AnswerListItemsEditor({
  items,
  onChange,
  disabled = false,
}: AnswerListItemsEditorProps) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const inputs = useRef(new Map<string, HTMLInputElement | null>());
  const [announce, setAnnounce] = useState("");
  // What to focus after the next render: an input (new item) or a move button (kept on the row).
  const [pending, setPending] = useState<{
    key: string;
    target: "input" | "up" | "down" | "add";
  } | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const problems = itemProblems(items);
  const full = items.length >= MASTER_LIMITS.answerListItems;

  useEffect(() => {
    if (!pending) return;
    if (pending.target === "add") {
      addButton.current?.focus();
      setPending(null);
      return;
    }
    const row = document.querySelector<HTMLElement>(`[data-item-key="${pending.key}"]`);
    if (pending.target === "input") {
      inputs.current.get(pending.key)?.focus();
    } else {
      const btn = (name: "up" | "down") =>
        row?.querySelector<HTMLButtonElement>(`[data-move="${name}"] button:not(:disabled)`);
      (btn(pending.target) ?? btn(pending.target === "up" ? "down" : "up"))?.focus();
    }
    setPending(null);
  }, [pending, items]);

  const move = (from: number, to: number, viaButton: "up" | "down" | null) => {
    const item = items[from];
    if (!item) return;
    onChange(moveItem(items, from, to));
    setAnnounce(`Item moved to position ${to + 1} of ${items.length}.`);
    if (viaButton) setPending({ key: item.key, target: viaButton });
  };

  const addAfter = (index: number) => {
    if (full) return;
    const fresh = blankItem();
    const next = [...items];
    next.splice(index + 1, 0, fresh);
    onChange(next);
    setPending({ key: fresh.key, target: "input" });
  };

  // dnd-kit announces by id by default ("item-3"); say positions instead.
  const place = (id: string | number | undefined) => items.findIndex((i) => i.key === id) + 1;
  const announcements: Announcements = {
    onDragStart: ({ active }) =>
      `Picked up item ${place(active.id)} of ${items.length}. Use the arrow keys to move it.`,
    onDragOver: ({ active, over }) =>
      over ? `Item ${place(active.id)} is over position ${place(over.id)} of ${items.length}.` : "",
    onDragEnd: ({ active, over }) =>
      over
        ? `Item ${place(active.id)} dropped at position ${place(over.id)} of ${items.length}.`
        : `Item ${place(active.id)} dropped where it was.`,
    onDragCancel: ({ active }) => `Move cancelled. Item ${place(active.id)} is back where it was.`,
  };

  const onDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    move(
      items.findIndex((i) => i.key === active.id),
      items.findIndex((i) => i.key === over.id),
      null,
    );
  };

  return (
    <fieldset className="m-0 min-w-0 border-0 p-0">
      <legend className="mb-1 p-0 text-[0.8125rem] font-semibold text-ink-2">
        Items ({items.length} of {MASTER_LIMITS.answerListItems})
      </legend>
      {items.length === 0 ? (
        <p className="m-0 mb-2 text-sm text-ink-3">No items yet. Add the first one below.</p>
      ) : (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragEnd={onDragEnd}
          accessibility={{ announcements }}
        >
          <SortableContext items={items.map((i) => i.key)} strategy={verticalListSortingStrategy}>
            <ol aria-label="Items in this list" className="m-0 flex list-none flex-col gap-1 p-0">
              {items.map((item, index) => (
                <Row
                  key={item.key}
                  item={item}
                  index={index}
                  last={items.length - 1}
                  problem={problems[item.key]}
                  disabled={disabled}
                  onLabel={(label) =>
                    onChange(items.map((i) => (i.key === item.key ? { ...i, label } : i)))
                  }
                  onMove={(to) => move(index, to, to < index ? "up" : "down")}
                  onRemove={() => {
                    const neighbour = items[index + 1] ?? items[index - 1];
                    onChange(items.filter((i) => i.key !== item.key));
                    setAnnounce(`Item ${index + 1} removed.`);
                    // Keep focus inside the list: the next item, else the Add item button.
                    setPending(
                      neighbour
                        ? { key: neighbour.key, target: "input" }
                        : { key: item.key, target: "add" },
                    );
                  }}
                  onEnter={() => addAfter(index)}
                  registerInput={(el) => {
                    inputs.current.set(item.key, el);
                  }}
                />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <Button
          ref={addButton}
          size="small"
          variant="outlined"
          disabled={disabled || full}
          onClick={() => addAfter(items.length - 1)}
          startIcon={<Icon name="Plus" decorative size={14} />}
        >
          Add item
        </Button>
        {full ? (
          <span className="text-ink-3">
            A list can have at most {MASTER_LIMITS.answerListItems} items.
          </span>
        ) : null}
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {announce}
      </div>
    </fieldset>
  );
}
