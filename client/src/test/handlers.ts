import { http, HttpResponse, type RequestHandler } from "msw";
import type { Me } from "@/api/hooks/me";

/** Problem+json response as the server sends it (CONTRACTS 3). */
export function problem(
  status: number,
  code: string,
  detail = "",
  extra: Record<string, unknown> = {},
) {
  return HttpResponse.json(
    { code, title: code, detail, traceId: "trace-0123456789", ...extra },
    { status },
  );
}

/** Handlers for a signed-in session: refresh, /me, logout, and an empty notification bell. */
export function sessionHandlers(me: Me): RequestHandler[] {
  return [
    http.post("*/api/v1/auth/refresh", () =>
      HttpResponse.json({
        accessToken: "boot-token",
        accessExpiresAt: "2099-01-01T00:00:00Z",
        mustChangePassword: me.user.mustChangePassword,
      }),
    ),
    http.get("*/api/v1/me", () => HttpResponse.json(me)),
    http.post("*/api/v1/auth/logout", () => new HttpResponse(null, { status: 204 })),
    http.get("*/api/v1/notifications/unread-count", () => HttpResponse.json({ count: 0 })),
    http.get("*/api/v1/notifications", () =>
      HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
    ),
  ];
}
