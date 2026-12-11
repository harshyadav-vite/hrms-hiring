import { Button, Menu, MenuItem } from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { fetchJobQr, type JobDetail, type QrFormat } from "@/api/hooks/jobs";
import { Icon } from "@/shared/components/feedback/Icon";
import { saveBlob } from "@/shared/utils/download";

export interface QrMenuProps {
  company: string;
  job: Pick<JobDetail, "id" | "slug" | "state" | "publicUrl">;
}

/** QR of the public link (F14): PNG and SVG downloads, the A4 poster print route, and (once
 * published) a link that opens the public careers page. */
export function QrMenu({ company, job }: QrMenuProps) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const menuId = useId();

  const download = async (format: QrFormat) => {
    setAnchor(null);
    try {
      saveBlob(await fetchJobQr(company, job.id, format), `${job.slug}-qr.${format}`);
    } catch (e) {
      toastApiError(e, "Could not download the QR code");
    }
  };
  const poster = () => {
    setAnchor(null);
    const url = `/print/jobs/${job.id}/poster?company=${encodeURIComponent(company)}`;
    if (!window.open(url, "_blank", "noopener")) toast.error("Allow pop-ups to open the poster.");
  };
  const live = job.state === "published";
  return (
    <>
      <Button
        variant="outlined"
        startIcon={<Icon name="QrCode" size={15} decorative />}
        aria-haspopup="menu"
        aria-expanded={anchor ? true : undefined}
        aria-controls={anchor ? menuId : undefined}
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        QR code
      </Button>
      <Menu id={menuId} anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}>
        <MenuItem onClick={() => void download("png")}>Download PNG</MenuItem>
        <MenuItem onClick={() => void download("svg")}>Download SVG</MenuItem>
        <MenuItem onClick={poster}>Print A4 poster</MenuItem>
        {live ? (
          <MenuItem
            component="a"
            href={job.publicUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => setAnchor(null)}
          >
            Open public page
          </MenuItem>
        ) : null}
        {live ? null : (
          <MenuItem disabled sx={{ whiteSpace: "normal", maxWidth: 260, fontSize: 12 }}>
            The link only works once the post is published.
          </MenuItem>
        )}
      </Menu>
    </>
  );
}
