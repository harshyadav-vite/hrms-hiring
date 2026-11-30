import { api, refreshSession } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";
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
  const me = await fetchMe();
  useAuthStore.getState().setSession({ ...token, me });
}

/** Sign in. The login endpoint is exempt from idempotency keys (rate limited instead, CONTRACTS 4.9). */
export function useLogin() {
  return useIdempotentMutation<LoginInput, TokenResponse>({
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
    .post("/auth/logout", undefined, { skipAuthRefresh: true, silentAuthFailure: true })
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
        await refreshSession();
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
    mutationFn: async (input, ctx) => {
      await api.post("/auth/password/reset", input, {
        idempotencyKey: ctx.idempotencyKey,
        skipAuthRefresh: true,
        silentAuthFailure: true,
      });
    },
  });
}
