import { Button } from "@mui/material";
import { Icon } from "@/shared/components/feedback";
import type { BuilderTabDef } from "./sectionRegistry";

export interface TabNavBarProps {
  tabs: readonly BuilderTabDef[];
  current: string;
  onGo(tabId: string): void;
  /** The last tab ends with "Done". */
  onDone(): void;
}

/**
 * Back / "Next: <tab>" at the bottom of every builder tab. Plain steps: tabs autosave, so Next only
 * moves; the host decides whether to ask before leaving (unsaved review-gated edits).
 */
export function TabNavBar({ tabs, current, onGo, onDone }: TabNavBarProps) {
  const index = tabs.findIndex((t) => t.id === current);
  const previous = index > 0 ? tabs[index - 1] : undefined;
  const next = index >= 0 && index < tabs.length - 1 ? tabs[index + 1] : undefined;
  return (
    <nav
      aria-label="Builder steps"
      className="mt-2 flex items-center justify-between gap-3 border-t border-line pt-4"
    >
      {previous ? (
        <Button
          variant="outlined"
          onClick={() => onGo(previous.id)}
          startIcon={<Icon name="ChevronLeft" size={16} decorative />}
        >
          Back<span className="sr-only">{` to ${previous.label}`}</span>
        </Button>
      ) : (
        <span />
      )}
      {next ? (
        <Button
          variant="contained"
          onClick={() => onGo(next.id)}
          endIcon={<Icon name="ChevronRight" size={16} decorative />}
        >
          {`Next: ${next.label}`}
        </Button>
      ) : (
        <Button variant="contained" onClick={onDone}>
          Done
        </Button>
      )}
    </nav>
  );
}
