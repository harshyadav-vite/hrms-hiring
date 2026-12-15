import { act, renderHook } from "@testing-library/react";
import { useStoredBoolean } from "./useStoredBoolean";

const KEY = "hrms.test.flag";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("useStoredBoolean", () => {
  it("starts with the fallback when nothing is stored", () => {
    expect(renderHook(() => useStoredBoolean(KEY, false)).result.current[0]).toBe(false);
    expect(renderHook(() => useStoredBoolean(KEY, true)).result.current[0]).toBe(true);
  });

  it("remembers the choice across mounts", () => {
    const first = renderHook(() => useStoredBoolean(KEY, false));
    act(() => first.result.current[1](true));
    expect(first.result.current[0]).toBe(true);
    expect(window.localStorage.getItem(KEY)).toBe("1");
    first.unmount();
    expect(renderHook(() => useStoredBoolean(KEY, false)).result.current[0]).toBe(true);
  });

  it("accepts an updater and stores false as 0", () => {
    window.localStorage.setItem(KEY, "1");
    const { result } = renderHook(() => useStoredBoolean(KEY, false));
    act(() => result.current[1]((v) => !v));
    expect(result.current[0]).toBe(false);
    expect(window.localStorage.getItem(KEY)).toBe("0");
  });

  it("ignores an unrecognised stored value", () => {
    window.localStorage.setItem(KEY, "maybe");
    expect(renderHook(() => useStoredBoolean(KEY, false)).result.current[0]).toBe(false);
  });

  it("falls back and keeps working when storage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const { result } = renderHook(() => useStoredBoolean(KEY, false));
    expect(result.current[0]).toBe(false);
    act(() => result.current[1](true));
    expect(result.current[0]).toBe(true);
  });
});
