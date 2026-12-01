import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { BACKGROUND_HEADERS } from "@/api/background";
import { useIdempotentMutation } from "@/api/errors";

/** CONTRACTS 4.17 notification payload. */
export interface NotificationItem {
  id: string;
  companySlug: string;
  type: string;
  title: string;
  body: string;
  link: string;
  createdAt: string;
  readAt: string | null;
}

export interface NotificationPreference {
  type: string;
  label: string;
  email: boolean;
}

/**
 * The bell spans companies, so "global" fills the company slot (AS-43: [domain, company, kind, ...]).
 * Mutations invalidate `all` = [domain, company].
 */
export const notificationKeys = {
  all: ["notifications", "global"] as const,
  count: ["notifications", "global", "count", "/notifications/unread-count"] as const,
  list: ["notifications", "global", "list", "/notifications", { pageSize: 25 }] as const,
  preferences: ["notifications", "global", "detail", "/notifications/preferences"] as const,
};

function asList(data: unknown): NotificationItem[] {
  if (Array.isArray(data)) return data as NotificationItem[];
  if (data && typeof data === "object" && Array.isArray((data as { results?: unknown }).results)) {
    return (data as { results: NotificationItem[] }).results;
  }
  return [];
}

/** Unread badge: polls every `/me.pollSeconds` while the tab is visible (A03: no websockets). */
export function useUnreadCount(pollSeconds: number) {
  return useQuery({
    queryKey: notificationKeys.count,
    // A poll, not activity: the header keeps polling from holding an idle session open (AS-55).
    queryFn: async ({ signal }) =>
      (
        await api.get<{ count: number }>("/notifications/unread-count", {
          headers: BACKGROUND_HEADERS,
          signal,
        })
      ).data.count,
    refetchInterval: pollSeconds * 1000,
    refetchIntervalInBackground: false,
    staleTime: 0,
  });
}

/** The latest notifications, loaded when the bell opens. */
export function useNotifications(enabled: boolean) {
  return useQuery({
    queryKey: notificationKeys.list,
    queryFn: async () =>
      asList((await api.get<unknown>("/notifications", { params: { pageSize: 25 } })).data),
    enabled,
    staleTime: 0,
  });
}

export function useMarkNotificationRead() {
  const qc = useQueryClient();
  return useIdempotentMutation<string, void>({
    mutationFn: async (id, ctx) => {
      await api.post(`/notifications/${encodeURIComponent(id)}/read`, undefined, {
        idempotencyKey: ctx.idempotencyKey,
      });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: notificationKeys.all }),
  });
}

export function useMarkAllNotificationsRead() {
  const qc = useQueryClient();
  return useIdempotentMutation<void, void>({
    mutationFn: async (_vars, ctx) => {
      await api.post("/notifications/read-all", undefined, { idempotencyKey: ctx.idempotencyKey });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: notificationKeys.all }),
  });
}

/** `GET /notifications/preferences` -> `{ preferences: [{ type, label, email }] }`. */
export function useNotificationPreferences() {
  return useQuery({
    queryKey: notificationKeys.preferences,
    queryFn: async () =>
      (await api.get<{ preferences: NotificationPreference[] }>("/notifications/preferences")).data
        .preferences,
  });
}

/**
 * `PUT /notifications/preferences`. The body is the complete list `{ preferences: [{ type, email }] }`,
 * so the call means the same whether the server replaces or merges (AS-49).
 */
export function useSaveNotificationPreferences() {
  const qc = useQueryClient();
  return useIdempotentMutation<
    NotificationPreference[],
    void,
    { previous: NotificationPreference[] | undefined }
  >({
    mutationFn: async (preferences, ctx) => {
      await api.put(
        "/notifications/preferences",
        { preferences: preferences.map((p) => ({ type: p.type, email: p.email })) },
        { idempotencyKey: ctx.idempotencyKey },
      );
    },
    onMutate: async (preferences) => {
      await qc.cancelQueries({ queryKey: notificationKeys.preferences });
      const previous = qc.getQueryData<NotificationPreference[]>(notificationKeys.preferences);
      qc.setQueryData(notificationKeys.preferences, preferences);
      return { previous };
    },
    onError: (_err, _vars, context) => {
      if (context?.previous) qc.setQueryData(notificationKeys.preferences, context.previous);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: notificationKeys.preferences }),
  });
}
