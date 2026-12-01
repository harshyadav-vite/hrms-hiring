import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import type { ApiError } from "@/api/errors";
import type { EmailType, SentMessage, SentSummary } from "@/shared/components/sent-history/types";

// (i) sent-history endpoints (CONTRACTS 8.3). The server needs `messages.history.view`; the caller gates the icon.

export function useSentMessages(
  company: string,
  applicationId: string | undefined,
  emailType: EmailType | undefined,
  enabled: boolean,
): UseQueryResult<SentMessage[], ApiError> {
  return useQuery<SentMessage[], ApiError>({
    queryKey: ["messages", company, "list", applicationId ?? null, emailType ?? null],
    queryFn: () =>
      api
        .get<{ results: SentMessage[] }>(
          cpath(company, `/applications/${applicationId}/messages`),
          {
            params: emailType ? { type: emailType } : {},
          },
        )
        .then((r) => r.data.results),
    enabled: enabled && Boolean(applicationId),
    staleTime: 0,
  });
}

export function useSentSummary(
  company: string,
  applicationIds: string[],
  emailType: EmailType | undefined,
  enabled: boolean,
): UseQueryResult<SentSummary, ApiError> {
  return useQuery<SentSummary, ApiError>({
    queryKey: ["messages", company, "summary", emailType ?? null, applicationIds],
    queryFn: () =>
      api
        .post<SentSummary>(cpath(company, "/messages/summary"), {
          applicationIds,
          ...(emailType ? { emailType } : {}),
        })
        .then((r) => r.data),
    enabled: enabled && applicationIds.length > 0,
    staleTime: 0,
  });
}
