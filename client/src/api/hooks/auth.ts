import { api, refreshSession } from "@/api/client";
import { useMutation } from "@tanstack/react-query";
import { useIdempotentMutation, type ApiError } from "@/api/errors";
import { fetchMe } from "@/api/hooks/me";
import { useAuthStore } from "@/shared/auth/authStore";

/** Response of login, refresh and (when the server returns one) password change. CONTRACTS 8.1. */
export interface TokenResponse {
  accessToken: string;
  accessExpiresAt: string;
  mustChangePassword: boolean;
}

export interface LoginInput {
  email: string;
  password: string;
}

/** Store the token, load the profile, and mark the app signed in. */
export async function establishSession(token: {
  accessToken: string;
  accessExpiresAt: string;
}): Promise<void> {
  const store = useAuthStore.getState();
  store.setToken(token.accessToken, token.accessExpiresAt);
  try {
    const me = await fetchMe();
    useAuthStore.getState().setSession({ ...token, me });
  } catch (e) {
    // A token without a profile is not a session: do not leave it in memory.
    useAuthStore.getState().setAnonymous();
    throw e;
  }
}

/**
 * Sign in. The login endpoint is exempt from idempotency keys (rate limited instead, CONTRACTS 4.9), so
 * this is a plain mutation: no key, nothing retained about the password between attempts, and the
 * mutation is dropped from the cache as soon as it settles (gcTime 0). The page also calls `reset()`.
 */
export function useLogin() {
  return useMutation<TokenResponse, ApiError, LoginInput>({
    gcTime: 0,
    retry: 0,
    mutationFn: async (input) => {
      const res = await api.post<TokenResponse>("/auth/login", input, {
        skipAuthRefresh: true,
        silentAuthFailure: true,
      });
      await establishSession(res.data);
      return res.data;
    },
  });
}

/**
 * End the session now, in every tab, and tell the server so the refresh family is revoked. The local
 * sign-out does not wait for the network (it must work offline and be instant).
 */
export function endSession(reason = "signed_out"): void {
  api
    .post("/auth/logout", {}, { skipAuthRefresh: true, silentAuthFailure: true })
    .catch(() => undefined);
  useAuthStore.getState().forceLogout(reason);
}

export function useLogout() {
  return useIdempotentMutation<void, void>({ mutationFn: () => Promise.resolve(endSession()) });
}

export interface ChangePasswordInput {
  currentPassword: string;
  newPassword: string;
}

/** `POST /auth/password/change`: the server rotates the session, so take the new token or refresh. */
export function useChangePassword() {
  return useIdempotentMutation<ChangePasswordInput, void>({
    gcTime: 0,
    mutationFn: async (input, ctx) => {
      const res = await api.post<Partial<TokenResponse> | undefined>(
        "/auth/password/change",
        input,
        {
          idempotencyKey: ctx.idempotencyKey,
        },
      );
      const body = res.data;
      if (
        body &&
        typeof body.accessToken === "string" &&
        typeof body.accessExpiresAt === "string"
      ) {
        await establishSession({
          accessToken: body.accessToken,
          accessExpiresAt: body.accessExpiresAt,
        });
      } else {
        await refreshSession({ tokenRejected: true });
        const token = useAuthStore.getState();
        if (token.accessToken && token.accessExpiresAt) {
          await establishSession({
            accessToken: token.accessToken,
            accessExpiresAt: token.accessExpiresAt,
          });
        }
      }
    },
  });
}

export function useForgotPassword() {
  return useIdempotentMutation<{ email: string }, void>({
    mutationFn: async (input, ctx) => {
      await api.post("/auth/password/forgot", input, {
        idempotencyKey: ctx.idempotencyKey,
        skipAuthRefresh: true,
        silentAuthFailure: true,
      });
    },
  });
}

export function useResetPassword() {
  return useIdempotentMutation<{ token: string; newPassword: string }, void>({
    gcTime: 0,
    mutationFn: async (input, ctx) => {
      await api.post("/auth/password/reset", input, {
        idempotencyKey: ctx.idempotencyKey,
        skipAuthRefresh: true,
        silentAuthFailure: true,
      });
    },
  });
}
