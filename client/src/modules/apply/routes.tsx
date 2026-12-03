import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "/careers/:company/jobs/:slug/apply",
    area: "public",
    title: "Apply",
    load: () => import("./pages/ApplyPage"),
  },
];
