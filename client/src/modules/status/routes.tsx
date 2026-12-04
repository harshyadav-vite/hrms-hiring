import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "/status/:token",
    area: "public",
    title: "Application status",
    load: () => import("./pages/StatusPage"),
  },
];
