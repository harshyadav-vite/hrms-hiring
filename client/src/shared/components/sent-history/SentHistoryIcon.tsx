import type { EmailType } from "./types";

export interface SentHistoryIconProps {
  company: string;
  applicationId?: string;
  applicationIds?: string[];
  emailType?: EmailType;
  /** Caller passes usePermission("messages.history.view"); default true. */
  canView?: boolean;
}

// Replaced by the real component in checkpoint C6.
export function SentHistoryIcon(props: SentHistoryIconProps): null {
  void props;
  return null;
}
