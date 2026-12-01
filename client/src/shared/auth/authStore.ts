import { create } from "zustand";
import type { Me } from "@/api/hooks/me";
import { getQueryClient } from "@/app/queryClient";
import { useUiStore } from "@/shared/store/ui";
import { broadcastLogout } from "./crossTab";

export type AuthStatus = "booting" | "anonymous" | "authenticated";

export interface AuthState {
  /** In memory only. The refresh token is an httpOnly cookie that JS never sees. */
  accessToken: string | null;
  accessExpiresAt: string | null;
  me: Me | null;
  status: AuthStatus;
  /** Why the last session ended (shown once on the login page), e.g. "SESSION_IDLE". */
  logoutReason: string | null;
  /** Replace the token after a refresh; keeps `me`. */
  setToken(accessToken: string, accessExpiresAt: string): void;
  /** Sign-in complete: token plus profile. */
  setSession(session: { accessToken: string; accessExpiresAt: string; me: Me }): void;
  setMe(me: Me): void;
  /** Bootstrap found no session. */
  setAnonymous(): void;
  /** End the session locally (and in other tabs), clear every cached query. */
  forceLogout(reason?: string, options?: { fromOtherTab?: boolean }): void;
  clearLogoutReason(): void;
}

export const useAuthStore = create<AuthState>()((set, get) => ({
  accessToken: null,
  accessExpiresAt: null,
  me: null,
  status: "booting",
  logoutReason: null,
  setToken: (accessToken, accessExpiresAt) => set({ accessToken, accessExpiresAt }),
  setSession: ({ accessToken, accessExpiresAt, me }) =>
    set({ accessToken, accessExpiresAt, me, status: "authenticated", logoutReason: null }),
  setMe: (me) => set({ me }),
  setAnonymous: () =>
    set({ accessToken: null, accessExpiresAt: null, me: null, status: "anonymous" }),
  forceLogout: (reason, options) => {
    const wasSignedIn = get().status === "authenticated" || get().accessToken !== null;
    set({
      accessToken: null,
      accessExpiresAt: null,
      me: null,
      status: "anonymous",
      // Only a session that existed has an ending worth explaining on the login page.
      logoutReason: wasSignedIn ? (reason ?? null) : get().logoutReason,
    });
    getQueryClient().clear();
    // The next person on this browser must not inherit this one's company or palette state.
    useUiStore.setState({ lastCompany: null, commandPaletteOpen: false });
    if (wasSignedIn && !options?.fromOtherTab) broadcastLogout(reason);
  },
  clearLogoutReason: () => set({ logoutReason: null }),
}));
