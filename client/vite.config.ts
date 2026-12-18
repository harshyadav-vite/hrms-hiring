import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// The repo/worktree .env sits one level above client/. It supplies VITE_PORT so each worktree gets
// its own port (CONTRACTS section 1.1). There is no /api proxy: the SPA calls the backend directly
// at VITE_API_URL from client/.env (see src/api/apiBase.ts).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, path.resolve(import.meta.dirname, ".."), "");
  const vitePort = Number(env.VITE_PORT ?? 5173);

  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
    server: {
      port: vitePort,
      strictPort: true,
      host: "127.0.0.1",
      fs: { allow: [import.meta.dirname, path.resolve(import.meta.dirname, "../shared")] },
    },
    test: {
      globals: true,
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      // Tests use same-origin /api/v1 paths whatever a developer has in client/.env.
      env: { VITE_API_URL: "" },
      css: false,
      include: ["src/**/*.test.{ts,tsx}"],
      // This PC runs several agents' test suites at once; 5 s defaults time out under that load.
      testTimeout: 30_000,
      hookTimeout: 30_000,
      // Half the cores: several units' suites share this PC; full parallelism starves jsdom tests.
      maxWorkers: "50%",
    },
  };
});
