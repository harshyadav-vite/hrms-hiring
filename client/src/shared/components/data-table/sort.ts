// Sort grammar (CONTRACTS section 3): "-field,field2" = field descending, then field2 ascending.

export interface SortKey {
  key: string;
  dir: "asc" | "desc";
}

export function parseSort(sort: string): SortKey[] {
  return sort
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) =>
      s.startsWith("-")
        ? { key: s.slice(1), dir: "desc" as const }
        : { key: s, dir: "asc" as const },
    );
}

export function formatSort(keys: SortKey[]): string {
  return keys.map((k) => (k.dir === "desc" ? `-${k.key}` : k.key)).join(",");
}

/**
 * Header click: none -> ascending -> descending -> none (back to the default sort).
 * With `additive` (Shift+click) the column joins or cycles inside the existing list.
 */
export function cycleSort(current: SortKey[], key: string, additive: boolean): SortKey[] {
  const existing = current.find((s) => s.key === key);
  const next: SortKey | null = !existing
    ? { key, dir: "asc" }
    : existing.dir === "asc"
      ? { key, dir: "desc" }
      : null;
  if (additive) {
    const others = current.filter((s) => s.key !== key);
    if (!existing) return [...others, next as SortKey];
    return next ? current.map((s) => (s.key === key ? next : s)) : others;
  }
  return next ? [next] : [];
}

export function ariaSortFor(current: SortKey[], key: string): "ascending" | "descending" | "none" {
  const found = current.find((s) => s.key === key);
  if (!found) return "none";
  return found.dir === "asc" ? "ascending" : "descending";
}
