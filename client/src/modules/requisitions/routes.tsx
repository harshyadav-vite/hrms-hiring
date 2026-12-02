import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "requisitions",
    area: "company",
    permission: "requisitions.view",
    title: "Requisitions",
    load: () => import("./pages/RequisitionsPage"),
  },
  {
    path: "requisitions/:id",
    area: "company",
    permission: "requisitions.view",
    title: "Requisition",
    load: () => import("./pages/RequisitionDetailPage"),
  },
];
