import { renderHook, act } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { server } from "@/test/msw";
import { api } from "./client";
import { applyFieldErrors, isApiError, normalizeError, toastApiError } from "./errors";

describe("normalizeError", () => {
  it("flattens problem+json", async () => {
    server.use(
      http.post("*/api/v1/x", () =>
        HttpResponse.json(
          {
            code: "VALIDATION_ERROR",
            title: "Invalid",
            detail: "Fix the fields",
            fieldErrors: { fullName: ["Required"], "address.line1": ["Too long"] },
            traceId: "abcdef123456",
          },
          { status: 400 },
        ),
      ),
    );
    const err = normalizeError(await api.post("/x", {}).catch((e: unknown) => e));
    expect(err).toMatchObject({
      status: 400,
      code: "VALIDATION_ERROR",
      title: "Invalid",
      detail: "Fix the fields",
      fieldErrors: { fullName: ["Required"], "address.line1": ["Too long"] },
      traceId: "abcdef123456",
    });
  });

  it("reports a network failure without a status", async () => {
    server.use(http.get("*/api/v1/x", () => HttpResponse.error()));
    const err = normalizeError(await api.get("/x").catch((e: unknown) => e));
    expect(err).toMatchObject({ status: 0, code: "NETWORK_ERROR" });
    expect(err.detail).toMatch(/connection/i);
  });

  it("copes with a non-JSON error page", async () => {
    server.use(
      http.get("*/api/v1/x", () =>
        HttpResponse.text("<html><body>Bad gateway</body></html>", {
          status: 502,
          headers: { "X-Request-Id": "req-98765432" },
        }),
      ),
    );
    const err = normalizeError(await api.get("/x").catch((e: unknown) => e));
    expect(err).toMatchObject({
      status: 502,
      code: "HTTP_502",
      title: "The server is not available",
      traceId: "req-98765432",
    });
    expect(err.detail).toBe("");
  });

  it("decodes a problem+json body that arrives as a Blob (responseType blob, e.g. exports)", async () => {
    server.use(
      http.get("*/api/v1/c/vdtc/applications/export", () =>
        HttpResponse.json(
          {
            code: "RATE_LIMITED",
            title: "Slow down",
            detail: "Exports are limited to 20 a minute.",
            traceId: "feedface12345678",
          },
          { status: 429 },
        ),
      ),
    );
    const err = await api
      .get("/c/vdtc/applications/export", { responseType: "blob" })
      .catch((e: unknown) => normalizeError(e));
    expect(err).toMatchObject({
      status: 429,
      code: "RATE_LIMITED",
      detail: "Exports are limited to 20 a minute.",
      traceId: "feedface12345678",
    });
  });

  it("copes with a Blob error body that is not JSON", async () => {
    server.use(
      http.get("*/api/v1/x", () => HttpResponse.text("<html>Bad gateway</html>", { status: 502 })),
    );
    const err = await api
      .get("/x", { responseType: "blob" })
      .catch((e: unknown) => normalizeError(e));
    expect(err).toMatchObject({ status: 502, code: "HTTP_502", detail: "" });
  });

  it("handles plain Error and unknown values, and is idempotent", () => {
    expect(normalizeError(new Error("boom"))).toMatchObject({
      code: "UNKNOWN_ERROR",
      detail: "boom",
    });
    expect(normalizeError("weird")).toMatchObject({ code: "UNKNOWN_ERROR", status: 0 });
    const once = normalizeError(new Error("x"));
    expect(normalizeError(once)).toBe(once);
    expect(isApiError(once)).toBe(true);
    expect(isApiError({})).toBe(false);
  });
});

describe("toastApiError", () => {
  it("shows the message with the first 8 characters of the trace id", () => {
    const spy = vi.spyOn(toast, "error").mockImplementation(() => "id");
    toastApiError({
      status: 500,
      code: "INTERNAL_ERROR",
      title: "Server error",
      detail: "Try later",
      fieldErrors: {},
      traceId: "0123456789abcdef",
    });
    expect(spy).toHaveBeenCalledWith("Try later · 01234567", undefined);
    spy.mockRestore();
  });

  it("falls back to the title, and stays quiet for a cancelled request", () => {
    const spy = vi.spyOn(toast, "error").mockImplementation(() => "id");
    toastApiError({
      status: 409,
      code: "CONFLICT",
      title: "Conflict",
      detail: "",
      fieldErrors: {},
    });
    expect(spy).toHaveBeenLastCalledWith("Conflict", undefined);
    spy.mockClear();
    toastApiError({
      status: 0,
      code: "CANCELED",
      title: "Request cancelled",
      detail: "",
      fieldErrors: {},
    });
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });
});

describe("applyFieldErrors", () => {
  interface Form {
    fullName: string;
    address: { line1: string };
  }

  it("lands server field errors on the matching form fields", async () => {
    server.use(
      http.post("*/api/v1/x", () =>
        HttpResponse.json(
          {
            code: "VALIDATION_ERROR",
            title: "Invalid",
            detail: "",
            fieldErrors: { fullName: ["Required", "Too short"], "address.line1": ["Too long"] },
          },
          { status: 400 },
        ),
      ),
    );
    const { result } = renderHook(() => {
      const form = useForm<Form>({ defaultValues: { fullName: "", address: { line1: "" } } });
      return { form, errors: form.formState.errors };
    });
    const error = await api.post("/x", {}).catch((e: unknown) => e);
    let applied = false;
    act(() => {
      applied = applyFieldErrors(error, result.current.form.setError);
    });
    expect(applied).toBe(true);
    expect(result.current.errors.fullName?.message).toBe("Required Too short");
    expect(result.current.errors.fullName?.type).toBe("server");
    expect(result.current.errors.address?.line1?.message).toBe("Too long");
  });

  it("returns false when there are no field errors", () => {
    const { result } = renderHook(() => ({ form: useForm<Form>() }));
    expect(
      applyFieldErrors(
        { status: 409, code: "CONFLICT", title: "x", detail: "y", fieldErrors: {} },
        result.current.form.setError,
      ),
    ).toBe(false);
  });
});
