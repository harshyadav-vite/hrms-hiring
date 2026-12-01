import { useSentSummary } from "@/api/hooks/sentHistory";
import type { EmailType } from "./types";

/**
 * J09: which of these applications were already sent the same email type in the last 24 hours.
 * Send dialogs show a warning for `recentIds` and let the user continue knowingly.
 */
export function useRepeatSendCheck(
  company: string,
  applicationIds: string[],
  emailType: EmailType | undefined,
): { recentIds: string[]; isLoading: boolean } {
  const q = useSentSummary(company, applicationIds, emailType, Boolean(emailType));
  return {
    recentIds: q.data?.sentWithin24h ?? [],
    isLoading: q.isLoading && q.fetchStatus !== "idle",
  };
}
