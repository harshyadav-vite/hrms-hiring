import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "settings/stages",
    area: "company",
    permission: "stages.manage",
    title: "Pipeline stages",
    load: () => import("./pages/StagesPage"),
  },
];
