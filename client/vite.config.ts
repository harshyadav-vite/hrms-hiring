import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// The repo/worktree .env sits one level above client/. It supplies VITE_PORT and DJANGO_PORT so
// each worktree gets its own ports (CONTRACTS section 1.1).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, path.resolve(import.meta.dirname, ".."), "");
  const vitePort = Number(env.VITE_PORT ?? 5173);
  const djangoPort = Number(env.DJANGO_PORT ?? 8000);

  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
    server: {
      port: vitePort,
      strictPort: true,
      host: "127.0.0.1",
      proxy: { "/api": { target: `http://127.0.0.1:${djangoPort}`, changeOrigin: false } },
      fs: { allow: [import.meta.dirname, path.resolve(import.meta.dirname, "../shared")] },
    },
    test: {
      globals: true,
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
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
