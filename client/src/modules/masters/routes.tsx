import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "settings/masters/:kind",
    area: "company",
    permission: "masters.view",
    title: "Masters",
    load: () => import("./pages/MastersPage"),
  },
];
