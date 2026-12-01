import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { IconAction } from "@/shared/components/feedback/Icon";
import { fetchMe, useMeSync } from "@/api/hooks/me";
import { useUnreadCount } from "@/api/hooks/notifications";
import { makeMe, signInAs } from "@/test/fixtures";
import { server } from "@/test/msw";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("background polling headers (AS-55)", () => {
  it("the unread-count poll sends X-HRMS-Background: 1", async () => {
    const seen: Array<string | null> = [];
    server.use(
      http.get("*/api/v1/notifications/unread-count", ({ request }) => {
        seen.push(request.headers.get("x-hrms-background"));
        return HttpResponse.json({ count: 3 });
      }),
    );
    const { result } = renderHook(() => useUnreadCount(60), { wrapper });
    await waitFor(() => expect(result.current.data).toBe(3));
    expect(seen).toEqual(["1"]);
  });

  it("the /me poll sends it, but the sign-in read of /me does not", async () => {
    const seen: Array<string | null> = [];
    server.use(
      http.get("*/api/v1/me", ({ request }) => {
        seen.push(request.headers.get("x-hrms-background"));
        return HttpResponse.json(makeMe());
      }),
    );
    await fetchMe(); // establishing a session is a real action
    expect(seen).toEqual([null]);

    signInAs(makeMe());
    renderHook(() => useMeSync(0.05), { wrapper });
    await waitFor(() => expect(seen.length).toBeGreaterThan(1), { timeout: 3000 });
    expect(seen.slice(1).every((v) => v === "1")).toBe(true);
  });
});

describe("IconAction typing", () => {
  it("accepts MUI's button size and a separate icon size in pixels", () => {
    render(<IconAction icon="Pencil" label="Edit" size="small" iconSize={14} />);
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });
});
