import Button from "@mui/material/Button";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import { useState } from "react";
import { Icon } from "@/shared/components/feedback";
import { runExport, type ExportFormat, type ExportRequest } from "./exportData";

interface Props {
  /** Builds the request for the chosen format from the grid's current view. */
  build(format: ExportFormat): ExportRequest;
  screen: string;
}

export function ExportMenu({ build, screen }: Props) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [busy, setBusy] = useState(false);

  const go = async (format: ExportFormat) => {
    setAnchor(null);
    setBusy(true);
    try {
      await runExport(build(format));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button
        variant="outlined"
        startIcon={<Icon name="Download" size={15} decorative />}
        aria-haspopup="menu"
        aria-expanded={Boolean(anchor)}
        disabled={busy}
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        {busy ? "Exporting…" : "Export"}
      </Button>
      <Menu
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        aria-label={`Export ${screen}`}
      >
        <MenuItem dense onClick={() => void go("xlsx")}>
          Excel (.xlsx)
        </MenuItem>
        <MenuItem dense onClick={() => void go("csv")}>
          CSV (.csv)
        </MenuItem>
      </Menu>
    </>
  );
}
