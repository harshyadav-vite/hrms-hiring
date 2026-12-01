import { X } from "lucide-react";
import type { FilterChip } from "./filterModel";

interface Props {
  chips: FilterChip[];
  search: string;
  onRemoveChip(chip: FilterChip): void;
  onClearSearch(): void;
  onClearAll(): void;
}

/** Removable chips for every applied filter plus "Clear all" (frontend guide: users must see why a grid is empty). */
export function FilterChips({ chips, search, onRemoveChip, onClearSearch, onClearAll }: Props) {
  if (chips.length === 0 && !search) return null;
  return (
    <ul className="dt-chips" aria-label="Active filters">
      {search && (
        <li className="dt-chip">
          <span className="dt-chip-text">Search: “{search}”</span>
          <button type="button" aria-label={`Remove search “${search}”`} onClick={onClearSearch}>
            <X size={12} aria-hidden="true" />
          </button>
        </li>
      )}
      {chips.map((chip) => (
        <li key={chip.id} className="dt-chip">
          <span className="dt-chip-text">{chip.text}</span>
          <button
            type="button"
            aria-label={`Remove filter ${chip.text}`}
            onClick={() => onRemoveChip(chip)}
          >
            <X size={12} aria-hidden="true" />
          </button>
        </li>
      ))}
      <li>
        <button type="button" className="dt-btn dt-btn--link" onClick={onClearAll}>
          Clear all
        </button>
      </li>
    </ul>
  );
}
