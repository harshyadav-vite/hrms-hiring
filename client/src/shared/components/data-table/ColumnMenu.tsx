import Popover from "@mui/material/Popover";
import { ArrowDown, ArrowUp, Columns3 } from "lucide-react";
import { useId, useState } from "react";
import { ChoiceRow } from "./fields";
import type { ColumnPrefs } from "./useColumnPrefs";

/** Show/hide, reorder (Up/Down buttons, no drag needed) and density; saved by useColumnPrefs. */
export function ColumnMenu<Row>({ prefs }: { prefs: ColumnPrefs<Row> }) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const headingId = useId();
  const last = prefs.ordered.length - 1;
  return (
    <>
      <button
        type="button"
        className="dt-btn"
        aria-haspopup="dialog"
        aria-expanded={Boolean(anchor)}
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        <Columns3 size={15} aria-hidden="true" />
        Columns
      </button>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: {
            className: "dt-theme",
            role: "dialog",
            "aria-labelledby": headingId,
            style: { maxHeight: "70vh" },
          },
        }}
      >
        <div className="dt-panel">
          <h3 id={headingId} style={{ margin: 0, fontSize: 14 }}>
            Columns
          </h3>
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {prefs.ordered.map((c, i) => (
              <li
                key={c.key}
                style={{ display: "flex", alignItems: "center", gap: 4, minHeight: 30 }}
              >
                <ChoiceRow
                  type="checkbox"
                  checked={!prefs.isHidden(c.key)}
                  onChange={(e) => prefs.setHidden(c.key, !e.target.checked)}
                >
                  {c.header}
                </ChoiceRow>
                <button
                  type="button"
                  className="dt-btn"
                  style={{ height: 24, padding: "0 4px" }}
                  aria-label={`Move ${c.header} up`}
                  disabled={i === 0}
                  onClick={() => prefs.move(c.key, -1)}
                >
                  <ArrowUp size={13} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className="dt-btn"
                  style={{ height: 24, padding: "0 4px" }}
                  aria-label={`Move ${c.header} down`}
                  disabled={i === last}
                  onClick={() => prefs.move(c.key, 1)}
                >
                  <ArrowDown size={13} aria-hidden="true" />
                </button>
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
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <button
              type="button"
              className="dt-btn"
              disabled={!prefs.isCustomised}
              onClick={prefs.reset}
            >
              Reset to default
            </button>
          </div>
        </div>
      </Popover>
    </>
  );
}
