import { Button, Tooltip } from "@mui/material";
import type { JobDetail } from "@/api/hooks/jobs";
import { Icon } from "@/shared/components/feedback/Icon";
import { copyJobLink } from "./copyJobLink";

export interface CopyLinkButtonProps {
  job: Pick<JobDetail, "state" | "publicUrl">;
}

/** "Copy link" next to the QR code: the public careers link of a published post. */
export function CopyLinkButton({ job }: CopyLinkButtonProps) {
  const live = job.state === "published";
  const button = (
    <Button
      variant="outlined"
      startIcon={<Icon name="Link" size={15} decorative />}
      disabled={!live}
      onClick={() => void copyJobLink(job.publicUrl)}
    >
      Copy link
    </Button>
  );
  if (live) return button;
  // a disabled button gets no pointer events: wrap it so the hint still shows
  return (
    <Tooltip title="The link works once the post is published.">
      <span>{button}</span>
    </Tooltip>
  );
}
