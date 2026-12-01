import { useCallback, useEffect, useMemo, useState } from "react";
import type { ColumnDef } from "./types";

// Column show/hide, order and density, saved per user per grid in localStorage under `dt:<id>`.
// Every storage access is wrapped: private windows and blocked storage must not break the grid.

export type Density = "compact" | "comfortable";

interface Saved {
  order?: string[];
  hidden?: string[];
  density?: Density;
}

export const prefsKey = (id: string) => `dt:${id}`;

function load(id: string): Saved {
  try {
    const raw = window.localStorage.getItem(prefsKey(id));
    if (!raw) return {};
    const v: unknown = JSON.parse(raw);
    if (typeof v !== "object" || v === null) return {};
    const o = v as Record<string, unknown>;
    const strs = (x: unknown): string[] | undefined =>
      Array.isArray(x) ? x.filter((s): s is string => typeof s === "string") : undefined;
    const order = strs(o.order);
    const hidden = strs(o.hidden);
    return {
      ...(order ? { order } : {}),
      ...(hidden ? { hidden } : {}),
      ...(o.density === "compact" || o.density === "comfortable" ? { density: o.density } : {}),
    };
  } catch {
    return {};
  }
}

function save(id: string, value: Saved): void {
  try {
    window.localStorage.setItem(prefsKey(id), JSON.stringify(value));
  } catch {
    /* storage unavailable: the choice lasts for this visit only */
  }
}

function clearSaved(id: string): void {
  try {
    window.localStorage.removeItem(prefsKey(id));
  } catch {
    /* ignore */
  }
}

export interface ColumnPrefs<Row> {
  /** Every column in the user's order. */
  ordered: ColumnDef<Row>[];
  /** The columns currently shown, in order. */
  visible: ColumnDef<Row>[];
  isHidden(key: string): boolean;
  setHidden(key: string, hidden: boolean): void;
  move(key: string, delta: -1 | 1): void;
  density: Density;
  setDensity(d: Density): void;
  reset(): void;
  isCustomised: boolean;
}

export function useColumnPrefs<Row>(
  id: string,
  columns: ColumnDef<Row>[],
  defaultDensity: Density,
): ColumnPrefs<Row> {
  const [saved, setSaved] = useState<Saved>(() => load(id));
  useEffect(() => setSaved(load(id)), [id]);

  const defaultOrder = useMemo(() => columns.map((c) => c.key), [columns]);
  const defaultHidden = useMemo(
    () => columns.filter((c) => c.hiddenByDefault).map((c) => c.key),
    [columns],
  );

  // Reconcile saved prefs with the current column list: drop unknown keys, append new columns.
  const orderKeys = useMemo(() => {
    const known = new Set(defaultOrder);
    const kept = (saved.order ?? []).filter((k) => known.has(k));
    const keptSet = new Set(kept);
    return [...kept, ...defaultOrder.filter((k) => !keptSet.has(k))];
  }, [saved.order, defaultOrder]);
  const hiddenSet = useMemo(
    () => new Set(saved.hidden ?? defaultHidden),
    [saved.hidden, defaultHidden],
  );

  const byKey = useMemo(() => new Map(columns.map((c) => [c.key, c])), [columns]);
  const ordered = useMemo(
    () => orderKeys.flatMap((k) => (byKey.has(k) ? [byKey.get(k) as ColumnDef<Row>] : [])),
    [orderKeys, byKey],
  );
  const visible = useMemo(() => ordered.filter((c) => !hiddenSet.has(c.key)), [ordered, hiddenSet]);
  const density = saved.density ?? defaultDensity;

  const commit = useCallback(
    (next: Saved) => {
      setSaved(next);
      save(id, next);
    },
    [id],
  );

  const setHidden = useCallback(
    (key: string, hide: boolean) => {
      const next = new Set(hiddenSet);
      if (hide) {
        // Never hide the last visible column.
        if (visible.length <= 1 && !hiddenSet.has(key)) return;
        next.add(key);
      } else next.delete(key);
      commit({ ...saved, order: orderKeys, hidden: [...next] });
    },
    [hiddenSet, visible.length, saved, orderKeys, commit],
  );

  const move = useCallback(
    (key: string, delta: -1 | 1) => {
      const i = orderKeys.indexOf(key);
      const j = i + delta;
      if (i < 0 || j < 0 || j >= orderKeys.length) return;
      const next = [...orderKeys];
      const a = next[i] as string;
      next[i] = next[j] as string;
      next[j] = a;
      commit({ ...saved, order: next, hidden: [...hiddenSet] });
    },
    [orderKeys, saved, hiddenSet, commit],
  );

  const setDensity = useCallback((d: Density) => commit({ ...saved, density: d }), [saved, commit]);
  const reset = useCallback(() => {
    clearSaved(id);
    setSaved({});
  }, [id]);

  return {
    ordered,
    visible,
    isHidden: (k) => hiddenSet.has(k),
    setHidden,
    move,
    density,
    setDensity,
    reset,
    isCustomised:
      saved.order !== undefined || saved.hidden !== undefined || saved.density !== undefined,
  };
}
