import type { ModuleRoute } from "@/app/registry-types";

// Area "admin": technical admin screens under /admin/. Keys are global (system.health.view, events.view).
export const routes: ModuleRoute[] = [
  {
    path: "system-health",
    area: "admin",
    permission: "system.health.view",
    title: "System health",
    load: () => import("./pages/SystemHealthPage"),
  },
  {
    path: "jobs-runs",
    area: "admin",
    permission: "system.health.view",
    title: "Background jobs",
    load: () => import("./pages/JobsRunsPage"),
  },
  {
    path: "events",
    area: "admin",
    permission: "events.view",
    title: "Activity log",
    load: () => import("./pages/EventLogPage"),
  },
];
