// Runtime settings for the flow tests. Read once, never printed.
//
// Order of precedence: process environment, then the worktree .env (../../.env from this file).
// Ports: VITE_PORT (client, default 5173) and DJANGO_PORT (API, default 8000). Playwright's own
// config reads the same process env, so run with the ports exported, e.g. (PowerShell):
//   $env:VITE_PORT="5233"; $env:DJANGO_PORT="8133"; npx playwright test tests/flows
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

function readDotEnv(): Record<string, string> {
  const file = fileURLToPath(new URL("../../.env", import.meta.url));
  if (!existsSync(file)) return {};
  const out: Record<string, string> = {};
  for (const line of readFileSync(file, "utf8").split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line);
    if (match?.[1] !== undefined) out[match[1]] = match[2] ?? "";
  }
  return out;
}

const dotenv = readDotEnv();

function setting(name: string): string | undefined {
  const fromProcess = process.env[name];
  if (fromProcess !== undefined && fromProcess !== "") return fromProcess;
  const fromFile = dotenv[name];
  return fromFile !== undefined && fromFile !== "" ? fromFile : undefined;
}

const vitePort = setting("VITE_PORT") ?? "5173";
const djangoPort = setting("DJANGO_PORT") ?? "8000";

export const env = {
  /** Browser origin of the Vite dev server (the same value Playwright uses as baseURL). */
  appOrigin: process.env.BASE_URL ?? `http://127.0.0.1:${vitePort}`,
  /** Django origin; the API lives under /api/v1. */
  apiOrigin: process.env.API_URL ?? `http://127.0.0.1:${djangoPort}`,
  /** Directory the stub mail transport writes .eml files to (MAIL_FILE_DIR). */
  mailDir: setting("MAIL_FILE_DIR"),
  /** Bootstrap technical admin (C08). The initial password comes from .env; never printed. */
  bootstrapEmail: setting("TECHNICAL_ADMIN_EMAIL") ?? "tech@vite.co.in",
  bootstrapPassword: setting("TECHNICAL_ADMIN_INITIAL_PASSWORD") ?? setting("E2E_ADMIN_PASSWORD"),
} as const;

export const apiBase = `${env.apiOrigin}/api/v1`;
