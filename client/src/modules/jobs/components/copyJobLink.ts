import { toast } from "sonner";

/** Copy a job post's public careers link and say so. Falls back to a select-and-copy prompt
 * text when the clipboard API is blocked (http on a LAN address, old browser). */
export async function copyJobLink(url: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(url);
    toast.success("Link copied");
  } catch {
    toast.error(`Could not copy automatically. The link is ${url}`);
  }
}
