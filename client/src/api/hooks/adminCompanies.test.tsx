import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { server } from "@/test/msw";
import { useWizardUsers } from "./adminCompanies";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("useWizardUsers", () => {
  it("asks for an allowed page size (25) and shows at most 20", async () => {
    const seen: URL[] = [];
    server.use(
      http.get("*/api/v1/users", ({ request }) => {
        seen.push(new URL(request.url));
        const results = Array.from({ length: 25 }, (_, i) => ({
          id: `u${i}`,
          fullName: `User ${i}`,
        }));
        return HttpResponse.json({ results, nextCursor: null, prevCursor: null, count: 25 });
      }),
    );
    const { result } = renderHook(() => useWizardUsers("ra", true), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(20));
    expect(seen[0]?.search).toBe("?search=ra&status=active&pageSize=25&sort=fullName");
  });
});
