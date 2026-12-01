import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Popover from "@mui/material/Popover";
import { useId, useState } from "react";
import { Icon } from "@/shared/components/feedback";
import { ChoiceRow } from "./fields";
import type { ColumnPrefs } from "./useColumnPrefs";

/** Show/hide, reorder (Up/Down buttons, no drag needed) and density; saved by useColumnPrefs. */
export function ColumnMenu<Row>({ prefs }: { prefs: ColumnPrefs<Row> }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const headingId = useId();
  const last = prefs.ordered.length - 1;
  return (
    <>
      <Button
        variant="outlined"
        startIcon={<Icon name="Columns3" size={15} decorative />}
        aria-haspopup="dialog"
        aria-expanded={Boolean(anchor)}
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        Columns
      </Button>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: { role: "dialog", "aria-labelledby": headingId, style: { maxHeight: "70vh" } },
        }}
      >
        <div className="dt-panel">
          <h3 id={headingId} className="dt-panel-title">
            Columns
          </h3>
          <ul className="dt-colist">
            {prefs.ordered.map((c, i) => (
              <li key={c.key}>
                <ChoiceRow
                  type="checkbox"
                  checked={!prefs.isHidden(c.key)}
                  onChange={(on) => prefs.setHidden(c.key, !on)}
                >
                  {c.header}
                </ChoiceRow>
                <IconButton
                  aria-label={`Move ${c.header} up`}
                  disabled={i === 0}
                  onClick={() => prefs.move(c.key, -1)}
                >
                  <Icon name="ArrowUp" size={14} decorative />
                </IconButton>
                <IconButton
                  aria-label={`Move ${c.header} down`}
                  disabled={i === last}
                  onClick={() => prefs.move(c.key, 1)}
                >
                  <Icon name="ArrowDown" size={14} decorative />
                </IconButton>
              </li>
            ))}
          </ul>
          <fieldset>
            <legend>Row density</legend>
            <ChoiceRow
              type="radio"
              name={`${headingId}-density`}
              checked={prefs.density === "compact"}
              onChange={() => prefs.setDensity("compact")}
            >
              Compact
            </ChoiceRow>
            <ChoiceRow
              type="radio"
              name={`${headingId}-density`}
              checked={prefs.density === "comfortable"}
              onChange={() => prefs.setDensity("comfortable")}
            >
              Comfortable
            </ChoiceRow>
          </fieldset>
          <div className="dt-panel-actions">
            <Button variant="outlined" disabled={!prefs.isCustomised} onClick={prefs.reset}>
              Reset to default
            </Button>
          </div>
        </div>
      </Popover>
    </>
  );
}
