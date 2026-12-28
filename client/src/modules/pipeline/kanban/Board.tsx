import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { IconButton, Menu, MenuItem } from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import type { ApplicantAction, ApplicationRow as RegistryRow } from "@/app/registry-types";
import { toastApiError } from "@/api/errors";
import {
  applicationKeys,
  useMoveApplication,
  type ApplicationRow,
  type BoardColumn,
  type BoardPayload,
} from "@/api/hooks/applications";
import type { PostHireStep } from "@/api/hooks/stages";
import { holdsPermission, useCurrentCompany } from "@/shared/auth";
import { ToneChip } from "@/shared/components/chips";
import { Icon } from "@/shared/components/feedback";
import { formatDate } from "@/shared/utils/format";
import { KnockoutFlags } from "../components/bits";
import { applyMove, canDrag, dropTarget, findCard, menuTargets, revertMove } from "./boardModel";

interface BoardProps {
  company: string;
  jobId: string;
  board: BoardPayload;
  actions: ApplicantAction[];
}

/**
 * Kanban for one job (H02). Drag works only inside the first group of columns; Interview .. Hired
 * are read-only with counts. Each card has a menu with "Move to ..." (the keyboard and touch way to do
 * the same move) and the registered actions. The move is shown at once and rolled back, with a
 * message, if the server refuses it.
 */
export function Board({ company, jobId, board, actions }: BoardProps) {
  const qc = useQueryClient();
  const move = useMoveApplication(company);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );
  const [announce, setAnnounce] = useState("");

  const moveCard = async (cardId: string, toStage: string) => {
    const key = applicationKeys.board(company, jobId);
    // A refetch landing after our optimistic write would paint the old column back over it.
    await qc.cancelQueries({ queryKey: key });
    const before = qc.getQueryData<BoardPayload>(key);
    if (!before) return;
    const found = findCard(before, cardId);
    if (!found) return;
    const fromStage = found.column.stage;
    const label = before.columns.find((c) => c.stage === toStage)?.label ?? toStage;
    qc.setQueryData<BoardPayload>(key, applyMove(before, cardId, toStage));
    try {
      await move.mutateAsync({ id: cardId, toStage });
      setAnnounce(`${found.card.number} moved to ${label}`);
    } catch (e) {
      // Put back only this card: other moves still in flight keep their optimistic place.
      qc.setQueryData<BoardPayload>(key, (current) =>
        current ? revertMove(current, cardId, fromStage, toStage) : current,
      );
      toastApiError(e, `${found.card.number} could not be moved to ${label}.`);
      setAnnounce(`${found.card.number} could not be moved`);
    } finally {
      void qc.invalidateQueries({ queryKey: key });
    }
  };

  const onDragEnd = (event: DragEndEvent) => {
    const overId = event.over?.id;
    if (overId === undefined) return;
    const target = dropTarget(board, String(event.active.id), String(overId));
    if (target) void moveCard(String(event.active.id), target);
    else
      toast.message("Cards can be moved by hand only between Applied, Screening and Shortlisted.");
  };

  return (
    <DndContext sensors={sensors} onDragEnd={onDragEnd}>
      <div
        className="flex min-h-0 flex-1 gap-3 overflow-x-auto pb-2"
        role="group"
        aria-label={`${board.job.title} pipeline`}
      >
        {board.columns.map((column) => (
          <ColumnView
            key={column.stage}
            company={company}
            jobId={jobId}
            board={board}
            column={column}
            actions={actions}
            onMove={moveCard}
          />
        ))}
        {(board.postHireSteps ?? []).map((step) => (
          <PostHireStepColumn key={step.key} step={step} />
        ))}
      </div>
      <p className="m-0 mt-1 text-xs text-ink-3">
        {board.closed.map((c) => `${c.label}: ${c.count}`).join(" · ")}
      </p>
      <p role="status" aria-live="polite" className="sr-only">
        {announce}
      </p>
    </DndContext>
  );
}

function ColumnView({
  company,
  jobId,
  board,
  column,
  actions,
  onMove,
}: {
  company: string;
  jobId: string;
  board: BoardPayload;
  column: BoardColumn;
  actions: ApplicantAction[];
  onMove(cardId: string, toStage: string): void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: column.stage, disabled: !column.movable });
  const headingId = useId();
  return (
    <section
      ref={setNodeRef}
      aria-labelledby={headingId}
      data-droppable={column.movable ? "true" : "false"}
      className={`flex w-72 shrink-0 flex-col rounded border bg-surface-2 ${
        isOver && column.movable ? "border-brand" : "border-line"
      }`}
    >
      <h2
        id={headingId}
        className="m-0 flex items-center justify-between px-2 py-1.5 text-sm font-semibold"
      >
        <span>
          {column.label}
          {column.stage.startsWith("custom:") ? (
            <span className="ml-1 text-xs font-normal text-ink-3">(custom)</span>
          ) : null}
        </span>
        <span className="flex items-center gap-1 text-xs font-normal text-ink-3">
          {column.movable ? null : (
            <>
              <Icon name="Lock" size={11} decorative />
              <span>Read-only</span>
            </>
          )}
          <span aria-label={`${column.count} applications`}>{column.count}</span>
        </span>
      </h2>
      <ul className="m-0 flex min-h-16 flex-1 list-none flex-col gap-2 overflow-y-auto p-2">
        {column.cards.map((card) => (
          <KanbanCard
            key={card.id}
            company={company}
            board={board}
            column={column}
            card={card}
            actions={actions}
            onMove={onMove}
          />
        ))}
      </ul>
      {column.hasMore ? (
        <Link
          className="px-2 pb-2 text-xs text-brand-text"
          to={`/c/${company}/applicants?applicants.job=${jobId}&applicants.stage=${encodeURIComponent(column.stage)}`}
        >
          Showing the newest {column.cards.length} of {column.count}. Open the list for all.
        </Link>
      ) : null}
    </section>
  );
}

/** A step after Hired that is not built yet ("Workman onboarding", U78): no cards, no drop target. */
function PostHireStepColumn({ step }: { step: PostHireStep }) {
  const headingId = useId();
  return (
    <section
      aria-labelledby={headingId}
      data-droppable="false"
      className="flex w-72 shrink-0 flex-col rounded border border-dashed border-line bg-surface-2"
    >
      <h2
        id={headingId}
        className="m-0 flex items-center justify-between gap-2 px-2 py-1.5 text-sm font-semibold"
      >
        <span>{step.label}</span>
        <ToneChip tone="warning" label="Under development" />
      </h2>
      <div className="flex flex-1 flex-col items-center justify-center gap-1 p-4 text-center">
        <Icon name="Clock" size={20} decorative />
        <p className="m-0 text-sm font-medium text-ink-2">Under development</p>
        <p className="m-0 text-xs text-ink-3">
          This step comes after Hired and is not available yet. Hired applicants stay in Hired.
        </p>
      </div>
    </section>
  );
}

function KanbanCard({
  company,
  board,
  column,
  card,
  actions,
  onMove,
}: {
  company: string;
  board: BoardPayload;
  column: BoardColumn;
  card: ApplicationRow;
  actions: ApplicantAction[];
  onMove(cardId: string, toStage: string): void;
}) {
  const draggable = canDrag(column, card);
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: card.id,
    disabled: !draggable,
  });
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const current = useCurrentCompany();
  const held = useMemo(() => new Set(current?.permissions ?? []), [current]);
  const targets = menuTargets(board, card.id);
  const rowAsRegistry = card as unknown as RegistryRow;
  const menuActions = actions
    .filter((a) => a.Single && a.id !== "move" && holdsPermission(held, a.permission))
    .sort((a, b) => a.order - b.order);
  const active = menuActions.find((a) => a.id === open);

  return (
    <li
      ref={setNodeRef}
      style={
        transform ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` } : undefined
      }
      className={`rounded border border-line bg-surface p-2 text-sm ${isDragging ? "opacity-70 shadow-lg" : ""}`}
    >
      <div className="flex items-start justify-between gap-1">
        <div className="min-w-0">
          <Link
            className="block truncate font-medium text-brand-text"
            to={`/c/${company}/applicants/${card.id}`}
          >
            {card.candidateName}
          </Link>
          <span className="font-mono text-xs text-ink-3">{card.number}</span>
        </div>
        <div className="flex shrink-0 items-center">
          {draggable ? (
            <button
              type="button"
              className="inline-flex h-6 w-6 cursor-grab items-center justify-center rounded text-ink-3"
              aria-label={`Drag ${card.number}`}
              {...attributes}
              {...listeners}
            >
              <Icon name="MoveHorizontal" size={14} decorative />
            </button>
          ) : null}
          <IconButton
            size="small"
            aria-label={`More actions for ${card.number}`}
            aria-haspopup="menu"
            onClick={(e) => setAnchor(e.currentTarget)}
          >
            <Icon name="EllipsisVertical" size={14} decorative />
          </IconButton>
        </div>
      </div>
      <p className="m-0 mt-1 text-xs text-ink-3">Applied {formatDate(card.appliedAt)}</p>
      <KnockoutFlags flags={card.knockoutFlags} />
      {card.tags.length > 0 ? (
        <ul aria-label="Tags" className="m-0 mt-1 flex list-none flex-wrap gap-1 p-0">
          {card.tags.map((t) => (
            <li key={t.id}>
              <ToneChip tone="neutral" label={t.name} />
            </li>
          ))}
        </ul>
      ) : null}
      <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}>
        {targets.map((t) => (
          <MenuItem
            key={t.stage}
            onClick={() => {
              setAnchor(null);
              onMove(card.id, t.stage);
            }}
          >
            Move to {t.label}
          </MenuItem>
        ))}
        {menuActions.map((a) => {
          const verdict = a.eligible(rowAsRegistry);
          return (
            <MenuItem
              key={a.id}
              disabled={verdict !== true}
              title={verdict === true ? undefined : verdict}
              onClick={() => {
                setAnchor(null);
                setOpen(a.id);
              }}
            >
              {a.label}
              {verdict === true ? "" : ` (${verdict})`}
            </MenuItem>
          );
        })}
        {targets.length === 0 && menuActions.length === 0 ? (
          <MenuItem disabled>No actions available</MenuItem>
        ) : null}
      </Menu>
      {active?.Single ? (
        <active.Single
          company={company}
          application={rowAsRegistry}
          onDone={() => setOpen(null)}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </li>
  );
}
