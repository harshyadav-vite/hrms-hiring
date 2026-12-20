import { apiUrl } from "./apiBase";

describe("apiUrl", () => {
  const origin = "http://10.0.0.5:8000";

  it("prefixes server-relative API paths with the API origin", () => {
    expect(apiUrl("/api/v1/public/companies/vdtc/logo", origin)).toBe(
      "http://10.0.0.5:8000/api/v1/public/companies/vdtc/logo",
    );
  });

  it("leaves absolute, blob and non-API URLs alone", () => {
    expect(apiUrl("https://cdn.example.com/logo.png", origin)).toBe(
      "https://cdn.example.com/logo.png",
    );
    expect(apiUrl("blob:http://x/1", origin)).toBe("blob:http://x/1");
    expect(apiUrl("/assets/logo.svg", origin)).toBe("/assets/logo.svg");
  });

  it("returns undefined for empty input", () => {
    expect(apiUrl(null, origin)).toBeUndefined();
    expect(apiUrl("", origin)).toBeUndefined();
  });

  it("keeps same-origin paths when no origin is configured", () => {
    expect(apiUrl("/api/v1/x", "")).toBe("/api/v1/x");
  });
});
