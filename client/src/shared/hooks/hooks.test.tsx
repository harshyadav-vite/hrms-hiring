import { act, renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { server } from "@/test/msw";
import { useDebounce } from "./useDebounce";
import { useListQuery } from "./useListQuery";
import { useUrlFilters } from "./useUrlFilters";
import { currentUrl, Providers } from "./testing";

function wrapperFor(route: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <Providers route={route}>{children}</Providers>;
  };
}

describe("useDebounce", () => {
  it("waits for the value to settle", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ v }) => useDebounce(v, 300), { initialProps: { v: "a" } });
    rerender({ v: "ab" });
    rerender({ v: "abc" });
    expect(result.current).toBe("a");
    act(() => {
      vi.advanceTimersByTime(299);
    });
    expect(result.current).toBe("a");
    act(() => {
      vi.advanceTimersByTime(2);
    });
    expect(result.current).toBe("abc");
    vi.useRealTimers();
  });
});

describe("useUrlFilters", () => {
  it("reads state from the query string", () => {
    const { result } = renderHook(() => useUrlFilters("jobs", { defaultSort: "-createdAt" }), {
      wrapper: wrapperFor("/c/vdtc/things?search=ravi&status=open,paused&createdAt_from=2026-11-01&sort=name&pageSize=100&cursor=abc"),
    });
    expect(result.current.search).toBe("ravi");
    expect(result.current.filters).toEqual({ status: "open,paused", createdAt_from: "2026-11-01" });
    expect(result.current.sort).toBe("name");
    expect(result.current.pageSize).toBe(100);
    expect(result.current.cursor).toBe("abc");
    expect(result.current.activeCount).toBe(3);
    expect(result.current.params).toEqual({
      status: "open,paused",
      createdAt_from: "2026-11-01",
      pageSize: "100",
      search: "ravi",
      sort: "name",
      cursor: "abc",
    });
  });

  it("falls back to defaults and rejects an unknown page size", () => {
    const { result } = renderHook(() => useUrlFilters("jobs", { defaultSort: "-createdAt" }), {
      wrapper: wrapperFor("/c/vdtc/things?pageSize=7"),
    });
    expect(result.current.sort).toBe("-createdAt");
    expect(result.current.pageSize).toBe(50);
  });

  it("writes filters, resets the cursor and clears everything", () => {
    const { result } = renderHook(() => useUrlFilters("jobs"), {
      wrapper: wrapperFor("/c/vdtc/things?cursor=abc&sort=name"),
    });
    act(() => result.current.setFilter("status", "open"));
    expect(currentUrl()).toBe("/c/vdtc/things?sort=name&status=open");
    act(() => result.current.setSearch("rav"));
    expect(currentUrl()).toContain("search=rav");
    act(() => result.current.setFilterMany({ createdAt_from: "2026-11-01", createdAt_to: "2026-11-30" }));
    expect(currentUrl()).toContain("createdAt_to=2026-11-30");
    act(() => result.current.setFilter("status", null));
    expect(currentUrl()).not.toContain("status=");
    act(() => result.current.clearAll());
    expect(currentUrl()).toBe("/c/vdtc/things?sort=name");
  });

  it("omits the default sort and page size from the URL", () => {
    const { result } = renderHook(() => useUrlFilters("jobs", { defaultSort: "-createdAt" }), {
      wrapper: wrapperFor("/c/vdtc/things"),
    });
    act(() => result.current.setSort("name"));
    expect(currentUrl()).toBe("/c/vdtc/things?sort=name");
    act(() => result.current.setSort("-createdAt"));
    act(() => result.current.setPageSize(250));
    expect(currentUrl()).toBe("/c/vdtc/things?pageSize=250");
    act(() => result.current.setPageSize(50));
    expect(currentUrl()).toBe("/c/vdtc/things");
  });

  it("keeps the cursor when only the cursor changes", () => {
    const { result } = renderHook(() => useUrlFilters("jobs"), { wrapper: wrapperFor("/c/vdtc/things") });
    act(() => result.current.setCursor("next1"));
    expect(currentUrl()).toBe("/c/vdtc/things?cursor=next1");
    act(() => result.current.setCursor(null));
    expect(currentUrl()).toBe("/c/vdtc/things");
  });
});

describe("useListQuery", () => {
  it("calls the company path with clean params and returns the envelope", async () => {
    let seen: URL | null = null;
    server.use(
      http.get("*/api/v1/c/vdtc/jobs", ({ request }) => {
        seen = new URL(request.url);
        return HttpResponse.json({ results: [{ id: "1" }], nextCursor: "n", prevCursor: null, count: 1 });
      }),
    );
    const { result } = renderHook(
      () => useListQuery<{ id: string }>("/jobs", { search: "x", sort: "", pageSize: "50", cursor: undefined }),
      { wrapper: wrapperFor("/c/vdtc/things") },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.count).toBe(1);
    expect(result.current.data?.nextCursor).toBe("n");
    const url = seen as URL | null;
    expect(url?.searchParams.get("search")).toBe("x");
    expect(url?.searchParams.get("pageSize")).toBe("50");
    expect(url?.searchParams.has("sort")).toBe(false);
  });

  it("uses the endpoint as is for global scope", async () => {
    server.use(
      http.get("*/api/v1/notifications", () =>
        HttpResponse.json({ results: [], nextCursor: null, prevCursor: null, count: 0 }),
      ),
    );
    const { result } = renderHook(() => useListQuery("/notifications", {}, { scope: "global" }), {
      wrapper: wrapperFor("/c/vdtc/things"),
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
  });
});
