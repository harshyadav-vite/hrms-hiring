import { QueryClient } from "@tanstack/react-query";

/** Statuses that will not change on a second try: do not retry them. */
function isClientError(error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status;
  return typeof status === "number" && status >= 400 && status < 500;
}

/**
 * CONTRACTS 9.2 defaults: staleTime 30 s, gcTime 5 min, queries retry once (never a 4xx),
 * mutations never retry (a retried write is how a record gets created twice).
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 5 * 60_000,
        retry: (failureCount, error) => failureCount < 1 && !isClientError(error),
        refetchOnWindowFocus: false,
      },
      mutations: { retry: 0 },
    },
  });
}

let active = createQueryClient();

/** The app's query client. The auth store clears it on logout, so it must be this one. */
export function getQueryClient(): QueryClient {
  return active;
}

/** Tests (and only tests) swap the client so the auth store clears the one under test. */
export function setQueryClient(client: QueryClient): void {
  active = client;
}
