import type { ApplicationRow, BoardColumn, BoardPayload } from "@/api/hooks/applications";

/**
 * Pure rules of the board (H02): a card can be dragged only among the first group of columns
 * (Applied, Screening, Shortlisted and custom sub-stages); Interview .. Hired are read-only, and a
 * card in them cannot be picked up. Everything else goes through its own dialog.
 */

export function findCard(
  board: BoardPayload,
  cardId: string,
): { card: ApplicationRow; column: BoardColumn } | null {
  for (const column of board.columns) {
    const card = column.cards.find((c) => c.id === cardId);
    if (card) return { card, column };
  }
  return null;
}

export function canDrag(column: BoardColumn, card: ApplicationRow): boolean {
  return column.movable && card.can.move && card.isOpen;
}

/** Where dropping `cardId` on column `overStage` would send it, or null when it is not allowed. */
export function dropTarget(board: BoardPayload, cardId: string, overStage: string): string | null {
  const found = findCard(board, cardId);
  if (!found || !canDrag(found.column, found.card)) return null;
  if (found.column.stage === overStage) return null;
  const target = board.columns.find((c) => c.stage === overStage);
  return target?.movable ? target.stage : null;
}

/** Targets offered by the card menu ("Move to ...") for keyboard and touch users. */
export function menuTargets(board: BoardPayload, cardId: string): BoardColumn[] {
  const found = findCard(board, cardId);
  if (!found || !canDrag(found.column, found.card)) return [];
  return board.columns.filter((c) => c.movable && c.stage !== found.column.stage);
}

/** The board as it will look after the move (optimistic update). Counts follow the cards. */
export function applyMove(board: BoardPayload, cardId: string, toStage: string): BoardPayload {
  const found = findCard(board, cardId);
  const target = board.columns.find((c) => c.stage === toStage);
  if (!found || !target) return board;
  const moved: ApplicationRow = {
    ...found.card,
    stage: target.stage,
    stageLabel: target.label,
  };
  return {
    ...board,
    columns: board.columns.map((c) => {
      if (c.stage === found.column.stage) {
        return { ...c, count: c.count - 1, cards: c.cards.filter((x) => x.id !== cardId) };
      }
      if (c.stage === target.stage) {
        return { ...c, count: c.count + 1, cards: [moved, ...c.cards] };
      }
      return c;
    }),
  };
}

/** Undo one optimistic move: the card goes back to `fromStage` only if it is still in `toStage`. */
export function revertMove(
  board: BoardPayload,
  cardId: string,
  fromStage: string,
  toStage: string,
): BoardPayload {
  const found = findCard(board, cardId);
  if (!found || found.column.stage !== toStage) return board;
  return applyMove(board, cardId, fromStage);
}
