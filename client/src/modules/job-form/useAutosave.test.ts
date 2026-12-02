import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiRequestError } from "@/api/errors";
import { useAutosave } from "./useAutosave";

interface Saved {
  updatedAt: string;
}

function setup(save: (value: string, version: string | null) => Promise<Saved>) {
  return renderHook(() =>
    useAutosave<string, Saved>({
      save,
      versionOf: (r) => r.updatedAt,
      initialVersion: "v0",
      delayMs: 1000,
    }),
  );
}

function stale() {
  return new ApiRequestError({
    status: 409,
    code: "STALE_WRITE",
    title: "Stale",
    detail: "Changed elsewhere",
    fieldErrors: {},
  });
}

describe("useAutosave", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("sends one request for a burst of changes, with the last value", async () => {
    const save = vi.fn().mockResolvedValue({ updatedAt: "v1" });
    const { result } = setup(save);
    act(() => {
      result.current.schedule("a");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });
    act(() => {
      result.current.schedule("ab");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });
    act(() => {
      result.current.schedule("abc");
    });
    expect(save).not.toHaveBeenCalled();
    expect(result.current.status).toBe("dirty");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("abc", "v0");
    expect(result.current.status).toBe("saved");
  });

  it("sends a change made during a save afterwards, with the new version", async () => {
    let release: (v: Saved) => void = () => undefined;
    const save = vi
      .fn()
      .mockImplementationOnce(() => new Promise<Saved>((r) => (release = r)))
      .mockResolvedValue({ updatedAt: "v2" });
    const { result } = setup(save);
    act(() => {
      result.current.schedule("one");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.status).toBe("saving");
    act(() => {
      result.current.schedule("two");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500); // timer fires while the first is still in flight
    });
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => {
      release({ updatedAt: "v1" });
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith("two", "v1");
    expect(result.current.status).toBe("saved");
  });

  it("stops on a stale write and resumes after reset", async () => {
    const save = vi.fn().mockRejectedValueOnce(stale()).mockResolvedValue({ updatedAt: "v9" });
    const { result } = setup(save);
    act(() => {
      result.current.schedule("mine");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.status).toBe("stale");
    expect(result.current.dirty).toBe(true);
    act(() => {
      result.current.schedule("more");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(save).toHaveBeenCalledTimes(1); // nothing is sent while out of date
    act(() => {
      result.current.reset("fresh");
    });
    expect(result.current.status).toBe("idle");
    act(() => {
      result.current.schedule("after reload");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenLastCalledWith("after reload", "fresh");
  });

  it("keeps the value after a failure and sends it again on flush", async () => {
    const failure = new ApiRequestError({
      status: 400,
      code: "VALIDATION_ERROR",
      title: "Bad",
      detail: "The form has problems",
      fieldErrors: {},
    });
    const save = vi.fn().mockRejectedValueOnce(failure).mockResolvedValue({ updatedAt: "v1" });
    const { result } = setup(save);
    act(() => {
      result.current.schedule("x");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.status).toBe("error");
    expect(result.current.error?.detail).toBe("The form has problems");
    await act(async () => {
      await result.current.flush();
    });
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith("x", "v0");
    expect(result.current.status).toBe("saved");
    expect(result.current.error).toBeNull();
  });

  it("sends what is pending when the screen is left", async () => {
    const save = vi.fn().mockResolvedValue({ updatedAt: "v1" });
    const { result, unmount } = setup(save);
    act(() => {
      result.current.schedule("last words");
    });
    unmount();
    await vi.advanceTimersByTimeAsync(0);
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("last words", "v0");
  });

  it("reports the outcome of a flush: saved, stale or error", async () => {
    const failure = new ApiRequestError({
      status: 400,
      code: "VALIDATION_ERROR",
      title: "Bad",
      detail: "Problems",
      fieldErrors: {},
    });
    const save = vi
      .fn()
      .mockResolvedValueOnce({ updatedAt: "v1" })
      .mockRejectedValueOnce(failure)
      .mockRejectedValueOnce(stale());
    const { result } = setup(save);
    let outcome = "";
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("saved"); // nothing pending
    act(() => {
      result.current.schedule("a");
    });
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("saved");
    act(() => {
      result.current.schedule("b");
    });
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("error");
    await act(async () => {
      outcome = await result.current.flush();
    });
    expect(outcome).toBe("stale");
  });

  it("tells onSaved about an edit made while the save was in flight, and setVersion moves the version", async () => {
    let release: (v: Saved) => void = () => undefined;
    const save = vi
      .fn()
      .mockImplementationOnce(() => new Promise<Saved>((r) => (release = r)))
      .mockResolvedValue({ updatedAt: "v2" });
    const seen: Array<string | null> = [];
    const { result } = renderHook(() =>
      useAutosave<string, Saved>({
        save,
        versionOf: (r) => r.updatedAt,
        initialVersion: "v0",
        delayMs: 1000,
        onSaved: (_r, _sent, pending) => seen.push(pending),
      }),
    );
    act(() => {
      result.current.schedule("one");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    act(() => {
      result.current.schedule("two");
    });
    await act(async () => {
      release({ updatedAt: "v1" });
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(seen[0]).toBe("two");
    act(() => {
      result.current.setVersion("published");
      result.current.schedule("three");
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenLastCalledWith("three", "published");
  });
});
