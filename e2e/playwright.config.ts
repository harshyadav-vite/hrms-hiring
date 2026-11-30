import { defineConfig } from "@playwright/test";

// Uses the installed Microsoft Edge: no browser download (PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD).
// BASE_URL defaults to the Vite dev server; API_URL to Django (both from the worktree .env ports).
const vitePort = process.env.VITE_PORT ?? "5173";
const djangoPort = process.env.DJANGO_PORT ?? "8000";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.BASE_URL ?? `http://127.0.0.1:${vitePort}`,
    channel: "msedge",
    trace: "retain-on-failure",
  },
  metadata: { apiUrl: process.env.API_URL ?? `http://127.0.0.1:${djangoPort}` },
});
