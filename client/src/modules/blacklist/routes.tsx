import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "blacklist",
    area: "company",
    permission: "blacklist.manage",
    title: "Blacklist",
    load: () => import("./pages/BlacklistPage"),
  },
];
