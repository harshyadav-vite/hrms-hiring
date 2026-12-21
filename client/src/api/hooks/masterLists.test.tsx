import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { server } from "@/test/msw";
import {
  REASON_CATEGORIES,
  reasonCategoryLabel,
  useAddSkills,
  useAnswerListItems,
  useAnswerListOptions,
  useReasonOptions,
  useSaveAnswerListItems,
  useSaveMasterList,
  useSignatoryOptions,
  useSkillSuggestions,
  useUnlistedSkills,
  useVenueOptions,
  venueText,
} from "./masterLists";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const base = {
  status: "active",
  deactivatedAt: null,
  deactivationReason: "",
  createdAt: "2026-12-15T09:00:00Z",
  updatedAt: "2026-12-15T09:00:00Z",
};

function page<T>(results: T[], nextCursor: string | null = null) {
  return HttpResponse.json({ results, nextCursor, prevCursor: null, count: results.length });
}

describe("master list hooks (U44)", () => {
  it("suggests active skill names through the server search", async () => {
    const seen: URL[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/masters/skills", ({ request }) => {
        seen.push(new URL(request.url));
        return page([
          { id: "s1", name: "MS Excel", ...base },
          { id: "s2", name: "MS Word", ...base },
        ]);
      }),
    );
    const { result } = renderHook(() => useSkillSuggestions("vdtc", " ms ", 20), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual(["MS Excel", "MS Word"]));
    expect(seen[0]?.searchParams.get("search")).toBe("ms");
    expect(seen[0]?.searchParams.get("status")).toBe("active");
    expect(seen[0]?.searchParams.get("pageSize")).toBe("25");
    // exact query: the server only accepts page sizes 25/50/100/250 (anything else is a 400)
    expect(seen[0]?.search).toBe("?status=active&pageSize=25&search=ms");
  });

  it("shows at most `limit` suggestions even though the page size is 25", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/skills", () =>
        page(Array.from({ length: 25 }, (_, i) => ({ id: `s${i}`, name: `Skill ${i}`, ...base }))),
      ),
    );
    const { result } = renderHook(() => useSkillSuggestions("vdtc", "", 20), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(20));
  });

  it("reads the skills that are not in the list", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/skills/unlisted", () =>
        HttpResponse.json({
          count: 1,
          truncated: false,
          results: [{ name: "Tally", jobs: 2, lastUsedAt: "2026-12-14T10:00:00Z" }],
        }),
      ),
    );
    const { result } = renderHook(() => useUnlistedSkills("vdtc"), { wrapper });
    await waitFor(() => expect(result.current.data?.count).toBe(1));
    expect(result.current.data?.results[0]).toMatchObject({ name: "Tally", jobs: 2 });
  });

  it("does not ask for unlisted skills when disabled", async () => {
    let called = false;
    server.use(
      http.get("*/api/v1/c/vdtc/masters/skills/unlisted", () => {
        called = true;
        return HttpResponse.json({ count: 0, truncated: false, results: [] });
      }),
    );
    const { result } = renderHook(() => useUnlistedSkills("vdtc", { enabled: false }), {
      wrapper,
    });
    await new Promise((r) => setTimeout(r, 30));
    expect(result.current.fetchStatus).toBe("idle");
    expect(called).toBe(false);
  });

  it("adds skills in one call and sends an idempotency key", async () => {
    let body: unknown;
    let key: string | null = null;
    server.use(
      http.post("*/api/v1/c/vdtc/masters/skills/bulk-create", async ({ request }) => {
        body = await request.json();
        key = request.headers.get("idempotency-key");
        return HttpResponse.json({
          created: 1,
          reactivated: 0,
          exists: 0,
          invalid: 0,
          results: [{ name: "Tally", outcome: "created", id: "s9" }],
        });
      }),
    );
    const { result } = renderHook(() => useAddSkills("vdtc"), { wrapper });
    result.current.mutate({ names: ["Tally"] });
    await waitFor(() => expect(result.current.data?.created).toBe(1));
    expect(body).toEqual({ names: ["Tally"] });
    expect(key).toBeTruthy();
  });

  it("lists reasons of one category in server order, active only", async () => {
    const seen: URL[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/masters/reasons", ({ request }) => {
        seen.push(new URL(request.url));
        return page([
          {
            id: "r1",
            label: "Accepted another offer",
            category: "offer_decline",
            position: 1,
            ...base,
          },
          { id: "r2", label: "Other", category: "offer_decline", position: 2, ...base },
        ]);
      }),
    );
    const { result } = renderHook(() => useReasonOptions("vdtc", "offer_decline"), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(2));
    expect(result.current.data?.map((r) => r.label)).toEqual(["Accepted another offer", "Other"]);
    expect(seen[0]?.searchParams.get("category")).toBe("offer_decline");
    expect(seen[0]?.searchParams.get("status")).toBe("active");
  });

  it("pages through every active row", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/signatories", ({ request }) => {
        const cursor = new URL(request.url).searchParams.get("cursor");
        return cursor
          ? page([{ id: "g2", name: "Priya Nair", title: "Partner", ...base }])
          : page([{ id: "g1", name: "Anita Rao", title: "Director, HR", ...base }], "c2");
      }),
    );
    const { result } = renderHook(() => useSignatoryOptions("vdtc"), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(2));
    expect(result.current.data?.[1]).toEqual({ id: "g2", name: "Priya Nair", title: "Partner" });
  });

  it("offers only locations that have an address as venues", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/locations", () =>
        page([
          { id: "l1", name: "Delhi", code: "DEL", address: "12 Connaught Place", ...base },
          { id: "l2", name: "Remote", code: "REM", address: "  ", ...base },
        ]),
      ),
    );
    const { result } = renderHook(() => useVenueOptions("vdtc"), { wrapper });
    await waitFor(() => expect(result.current.data).toHaveLength(1));
    const venue = result.current.data?.[0];
    expect(venue && venueText(venue)).toBe("Delhi: 12 Connaught Place");
  });

  it("keeps venue text within the 300 character limit", () => {
    const long = venueText({ id: "x", name: "Head office", address: "a".repeat(400) });
    expect(long).toHaveLength(300);
    expect(long.startsWith("Head office: a")).toBe(true); // the address is cut, never the name
  });

  it("lists answer lists with their item counts", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists", () =>
        page([{ id: "a1", name: "Notice period", description: "", itemCount: 5, ...base }]),
      ),
    );
    const { result } = renderHook(() => useAnswerListOptions("vdtc"), { wrapper });
    await waitFor(() => expect(result.current.data?.[0]?.itemCount).toBe(5));
  });

  it("reads and replaces answer-list items, keeping ids", async () => {
    let put: { items: unknown[]; expectedUpdatedAt?: string } | undefined;
    server.use(
      http.get("*/api/v1/c/vdtc/masters/answer-lists/a1/items", () =>
        HttpResponse.json({
          id: "a1",
          updatedAt: "2026-12-15T09:00:00Z",
          items: [{ id: "i1", label: "Immediate", position: 0 }],
        }),
      ),
      http.put("*/api/v1/c/vdtc/masters/answer-lists/a1/items", async ({ request }) => {
        put = (await request.json()) as typeof put;
        return HttpResponse.json({
          id: "a1",
          updatedAt: "2026-12-15T09:05:00Z",
          items: [
            { id: "i1", label: "Right away", position: 0 },
            { id: "i2", label: "15 days", position: 1 },
          ],
        });
      }),
    );
    const read = renderHook(() => useAnswerListItems("vdtc", "a1"), { wrapper });
    await waitFor(() => expect(read.result.current.data?.items).toHaveLength(1));
    const save = renderHook(() => useSaveAnswerListItems("vdtc"), { wrapper });
    save.result.current.mutate({
      listId: "a1",
      items: [{ id: "i1", label: "Right away" }, { label: "15 days" }],
      expectedUpdatedAt: "2026-12-15T09:00:00Z",
    });
    await waitFor(() => expect(save.result.current.data?.items).toHaveLength(2));
    expect(put?.items).toEqual([{ id: "i1", label: "Right away" }, { label: "15 days" }]);
    expect(put?.expectedUpdatedAt).toBe("2026-12-15T09:00:00Z");
  });

  it("does not fetch items without a list id", async () => {
    const { result } = renderHook(() => useAnswerListItems("vdtc", undefined), { wrapper });
    await new Promise((r) => setTimeout(r, 20));
    expect(result.current.fetchStatus).toBe("idle");
  });

  it("creates and edits rows with extra fields", async () => {
    const calls: Array<{ method: string; url: string; body: unknown }> = [];
    server.use(
      http.post("*/api/v1/c/vdtc/masters/signatories", async ({ request }) => {
        calls.push({ method: "POST", url: request.url, body: await request.json() });
        return HttpResponse.json(
          { id: "g1", name: "Anita Rao", title: "Director", ...base },
          { status: 201 },
        );
      }),
      http.patch("*/api/v1/c/vdtc/masters/locations/l1", async ({ request }) => {
        calls.push({ method: "PATCH", url: request.url, body: await request.json() });
        return HttpResponse.json({ id: "l1", name: "Delhi", code: "DEL", address: "New", ...base });
      }),
    );
    const create = renderHook(() => useSaveMasterList("vdtc", "signatories"), { wrapper });
    create.result.current.mutate({ values: { name: "Anita Rao", title: "Director" } });
    await waitFor(() => expect(create.result.current.isSuccess).toBe(true));
    const edit = renderHook(() => useSaveMasterList("vdtc", "locations"), { wrapper });
    edit.result.current.mutate({
      id: "l1",
      values: { address: "New" },
      expectedUpdatedAt: "2026-12-15T09:00:00Z",
    });
    await waitFor(() => expect(edit.result.current.isSuccess).toBe(true));
    expect(calls[0]?.body).toEqual({ name: "Anita Rao", title: "Director" });
    expect(calls[1]?.body).toEqual({ address: "New", expectedUpdatedAt: "2026-12-15T09:00:00Z" });
  });

  it("knows the eight reason categories and which ones candidates see", () => {
    expect(REASON_CATEGORIES.map((c) => c.value)).toHaveLength(8);
    expect(reasonCategoryLabel("offer_withdraw")).toBe("Offer withdrawn");
    expect(reasonCategoryLabel("something_else")).toBe("something_else");
    expect(REASON_CATEGORIES.filter((c) => c.public).map((c) => c.value)).toEqual([
      "offer_decline",
      "candidate_withdraw",
      "interview_cant_attend",
    ]);
  });
});
