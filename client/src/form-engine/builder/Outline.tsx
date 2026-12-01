// Left pane: the form as sections and questions. Click/Enter selects and scrolls to an item. Items
// reorder by drag, or without a mouse: focus the grip, press Space to lift, arrow keys to move, Space to
// drop, Esc to cancel (dnd-kit keyboard sensor + live-region announcements). Alt+Arrow on the grip
// moves one step at once.
import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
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
import type { KeyboardEvent } from "react";
import { Icon } from "@/shared/components/feedback/Icon";
import type { Question, Section } from "../schema";
import { useBuilderActions } from "./actions";
import type { CheckResult } from "./check";
import { useBuilderUi } from "./context";
import { describeQuestionPosition, describeSectionPosition, resolveDrop } from "./nav";
import { findQuestion, findSection, isLockedQuestion, isLockedSection } from "./ops";
import { useBuilderStore, useBuilderStoreApi } from "./store";

/** dnd-kit moves items with a translate; `@dnd-kit/utilities` is not a direct dependency, so format it here. */
function toTransform(t: { x: number; y: number } | null): string | undefined {
  return t ? `translate3d(${Math.round(t.x)}px, ${Math.round(t.y)}px, 0)` : undefined;
}

function reveal(selector: string) {
  document.querySelector<HTMLElement>(selector)?.scrollIntoView?.({ block: "nearest" });
}

export function Outline({ check }: { check: CheckResult }) {
  const schema = useBuilderStore((s) => s.schema);
  const store = useBuilderStoreApi();
  const { announce, readOnly } = useBuilderUi();

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // Always read the schema at the moment of the announcement (a drop changes it before we speak).
  const nameOf = (id: string): string => {
    const current = store.getState().schema;
    const section = findSection(current, id);
    if (section) return `section ${section.index + 1}, ${section.section.title.trim() || "untitled"}`;
    const q = findQuestion(current, id);
    return q ? `question ${q.question.label.trim() || "untitled"}` : "item";
  };
  const where = (id: string): string => {
    const current = store.getState().schema;
    return findSection(current, id) ? describeSectionPosition(current, id) : describeQuestionPosition(current, id);
  };

  const announcements: Announcements = {
    onDragStart: ({ active }) => `Picked up ${nameOf(String(active.id))}, ${where(String(active.id))}.`,
    onDragOver: ({ active, over }) =>
      over ? `${nameOf(String(active.id))} is over ${nameOf(String(over.id))}.` : `${nameOf(String(active.id))} is no longer over a place to drop.`,
    onDragEnd: ({ active, over }) =>
      over ? `Dropped ${nameOf(String(active.id))} over ${nameOf(String(over.id))}.` : `Dropped ${nameOf(String(active.id))}; it was not moved.`,
    onDragCancel: ({ active }) => `Move cancelled. ${nameOf(String(active.id))} is back where it was.`,
  };

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (readOnly || !over) return;
    const activeId = String(active.id);
    const target = resolveDrop(store.getState().schema, activeId, String(over.id));
    if (target.kind === "refuse") {
      if (target.reason) announce(target.reason);
      return;
    }
    const res =
      target.kind === "section"
        ? store.getState().moveSection(activeId, target.index)
        : store.getState().moveQuestion(activeId, target.sectionId, target.index);
    announce(res.ok ? `Moved to ${where(activeId)}.` : res.reason);
  };

  return (
    <nav aria-label="Form outline">
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragEnd={onDragEnd}
        accessibility={{
          announcements,
          screenReaderInstructions: {
            draggable:
              "To reorder, focus the grip and press Space to pick the item up. Use the arrow keys to move it, Space to drop it, Escape to cancel. Alt with an arrow key moves it one step at once.",
          },
        }}
      >
        <SortableContext items={schema.sections.map((s) => s.id)} strategy={verticalListSortingStrategy}>
          <ol className="m-0 flex list-none flex-col gap-2 p-0">
            {schema.sections.map((section, i) => (
              <OutlineSection key={section.id} section={section} index={i} check={check} />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
    </nav>
  );
}

function Grip({
  label,
  attributes,
  listeners,
  setRef,
  onAltArrow,
}: {
  label: string;
  attributes: Record<string, unknown>;
  listeners: Record<string, unknown> | undefined;
  setRef: (el: HTMLElement | null) => void;
  onAltArrow: (dir: -1 | 1) => void;
}) {
  const dndKeyDown = listeners?.["onKeyDown"] as ((e: KeyboardEvent<HTMLElement>) => void) | undefined;
  return (
    <button
      type="button"
      ref={setRef}
      {...attributes}
      {...listeners}
      aria-label={label}
      onKeyDown={(e) => {
        if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
          e.preventDefault();
          onAltArrow(e.key === "ArrowUp" ? -1 : 1);
          return;
        }
        dndKeyDown?.(e);
      }}
      className="inline-flex shrink-0 cursor-grab touch-none items-center rounded-ui border-0 bg-transparent p-1 text-ink-3 hover:bg-surface-3"
    >
      <Icon name="ChevronsUpDown" decorative size={14} />
    </button>
  );
}

function OutlineSection({ section, index, check }: { section: Section; index: number; check: CheckResult }) {
  const store = useBuilderStoreApi();
  const actions = useBuilderActions();
  const { readOnly } = useBuilderUi();
  const schema = useBuilderStore((s) => s.schema);
  const selection = useBuilderStore((s) => s.selection);
  const locked = isLockedSection(schema, section);
  const sortable = useSortable({ id: section.id, disabled: locked || readOnly });
  const selected = selection?.type === "section" && selection.id === section.id;
  const title = section.title.trim() || `Section ${index + 1}`;

  return (
    <li
      ref={sortable.setNodeRef}
      data-sortable-node
      style={{ transform: toTransform(sortable.transform), transition: sortable.transition, opacity: sortable.isDragging ? 0.6 : 1 }}
    >
      <div className="flex items-center gap-1">
        {locked ? (
          <Icon name="Lock" label="Always included" size={14} className="mx-1 shrink-0 text-ink-3" />
        ) : !readOnly ? (
          <Grip
            label={`Reorder section ${index + 1}: ${title}`}
            attributes={sortable.attributes as unknown as Record<string, unknown>}
            listeners={sortable.listeners as Record<string, unknown> | undefined}
            setRef={sortable.setActivatorNodeRef}
            onAltArrow={(dir) => actions.stepSection(section.id, dir)}
          />
        ) : null}
        <button
          type="button"
          aria-current={selected ? "true" : undefined}
          onClick={() => {
            store.getState().select({ type: "section", id: section.id });
            reveal(`[data-section-id="${section.id}"]`);
          }}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-1 rounded-ui border-0 bg-transparent px-1 py-1 text-left font-semibold text-ink-1 hover:bg-surface-3"
        >
          <span className="min-w-0 flex-1 truncate">{title}</span>
          {check.byId.has(section.id) ? <Icon name="CircleAlert" label="Has problems" size={14} className="text-danger" /> : null}
        </button>
      </div>
      <SortableContext items={section.items.map((q) => q.id)} strategy={verticalListSortingStrategy}>
        <ol className="m-0 ml-3 flex min-h-2 list-none flex-col gap-0.5 border-l border-line p-0 pl-2">
          {section.items.map((q, qi) => (
            <OutlineQuestion key={q.id} question={q} index={qi} total={section.items.length} sectionTitle={title} check={check} />
          ))}
        </ol>
      </SortableContext>
    </li>
  );
}

function OutlineQuestion({
  question,
  index,
  total,
  sectionTitle,
  check,
}: {
  question: Question;
  index: number;
  total: number;
  sectionTitle: string;
  check: CheckResult;
}) {
  const store = useBuilderStoreApi();
  const actions = useBuilderActions();
  const { readOnly } = useBuilderUi();
  const locked = isLockedQuestion(question);
  const sortable = useSortable({ id: question.id, disabled: locked || readOnly });
  const selected = useBuilderStore((s) => s.selection?.type === "question" && s.selection.id === question.id);
  const name = question.label.trim() || "Untitled question";

  return (
    <li
      ref={sortable.setNodeRef}
      data-sortable-node
      style={{ transform: toTransform(sortable.transform), transition: sortable.transition, opacity: sortable.isDragging ? 0.6 : 1 }}
      className="flex items-center gap-1"
    >
      {locked ? (
        <Icon name="Lock" label="Always included" size={12} className="mx-1 shrink-0 text-ink-3" />
      ) : !readOnly ? (
        <Grip
          label={`Reorder question ${index + 1} of ${total} in ${sectionTitle}: ${name}`}
          attributes={sortable.attributes as unknown as Record<string, unknown>}
          listeners={sortable.listeners as Record<string, unknown> | undefined}
          setRef={sortable.setActivatorNodeRef}
          onAltArrow={(dir) => actions.stepQuestion(question.id, dir)}
        />
      ) : null}
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={() => {
          store.getState().select({ type: "question", id: question.id }, { focus: true });
          reveal(`[data-question-id="${question.id}"]`);
        }}
        className={`flex min-w-0 flex-1 cursor-pointer items-center gap-1 rounded-ui border-0 px-1 py-0.5 text-left text-ink-2 hover:bg-surface-3 ${selected ? "bg-surface-3" : "bg-transparent"}`}
      >
        <span className={`min-w-0 flex-1 truncate ${question.label.trim() ? "" : "italic"}`}>{name}</span>
        {check.byId.has(question.id) ? <Icon name="CircleAlert" label="Has problems" size={14} className="text-danger" /> : null}
      </button>
    </li>
  );
}
