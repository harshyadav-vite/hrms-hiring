import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { BACKGROUND_HEADERS } from "@/api/background";
import { useAuthStore } from "@/shared/auth/authStore";
import type { Branding } from "@/theme/branding";

export type { Branding };

/** `GET /api/v1/me` (CONTRACTS 8.1). */
export interface MeUser {
  id: string;
  email: string;
  fullName: string;
  employeeId: string;
  isTechnicalAdmin: boolean;
  mustChangePassword: boolean;
}

export interface MeCompany {
  slug: string;
  code: string;
  name: string;
  /** Display only. Never branch on a role name: gate on `permissions` (usePermission). */
  roles: string[];
  permissions: string[];
  departmentIds: string[];
  setupComplete: boolean;
  branding: Branding;
}

export interface MeSession {
  accessExpiresAt: string;
  absoluteExpiresAt: string;
  idleTimeoutSeconds: number;
  idleWarningSeconds: number;
}

export interface Me {
  user: MeUser;
  companies: MeCompany[];
  defaultCompany: string | null;
  session: MeSession;
  pollSeconds: number;
  environment: string;
  version: string;
}

/** Keys follow AS-43: [domain, company, kind, ...]. "global" stands in for the company. */
export const meKeys = {
  all: ["me", "global"] as const,
  detail: ["me", "global", "detail", "/me"] as const,
};

/** `background: true` marks the re-read as a poll, so it does not count as user activity (AS-55). */
export async function fetchMe(
  signal?: AbortSignal,
  options: { background?: boolean } = {},
): Promise<Me> {
  const res = await api.get<Me>("/me", {
    ...(signal ? { signal } : {}),
    ...(options.background ? { headers: BACKGROUND_HEADERS } : {}),
  });
  return res.data;
}

/**
 * Keep the profile fresh: re-read `/me` every `pollSeconds` while the tab is visible, so a company or
 * role the admin removed disappears from menus on the user's next minute (plan: "Changes apply at
 * once"). The store is only touched when something actually changed.
 */
export function useMeSync(pollSeconds: number): void {
  const me = useAuthStore((s) => s.me);
  useQuery({
    queryKey: meKeys.detail,
    queryFn: async ({ signal }) => {
      const fresh = await fetchMe(signal, { background: true });
      const state = useAuthStore.getState();
      if (state.status === "authenticated" && JSON.stringify(state.me) !== JSON.stringify(fresh)) {
        state.setMe(fresh);
      }
      return fresh;
    },
    ...(me ? { initialData: me, initialDataUpdatedAt: Date.now() } : {}),
    staleTime: pollSeconds * 1000,
    refetchInterval: pollSeconds * 1000,
    refetchIntervalInBackground: false,
  });
}
