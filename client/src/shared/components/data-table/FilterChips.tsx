import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import { Icon } from "@/shared/components/feedback";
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
          <IconButton aria-label={`Remove search “${search}”`} onClick={onClearSearch}>
            <Icon name="X" size={12} decorative />
          </IconButton>
        </li>
      )}
      {chips.map((chip) => (
        <li key={chip.id} className="dt-chip">
          <span className="dt-chip-text">{chip.text}</span>
          <IconButton aria-label={`Remove filter ${chip.text}`} onClick={() => onRemoveChip(chip)}>
            <Icon name="X" size={12} decorative />
          </IconButton>
        </li>
      ))}
      <li>
        <Button variant="text" onClick={onClearAll}>
          Clear all
        </Button>
      </li>
    </ul>
  );
}
