import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";
import { server } from "./msw";

// A lazily imported page can take a few seconds to compile the first time on a busy machine.
configure({ asyncUtilTimeout: 15_000 });

beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  cleanup();
  window.localStorage.removeItem("hrms-refresh-lease"); // a test that abandons a refresh must not block the next
  server.resetHandlers();
});
afterAll(() => server.close());
