import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// `/careers/:company/jobs/:slug/apply` is built by U20.
export const routes: ModuleRoute[] = [
  {
    path: "/careers/:company",
    area: "public",
    title: "Careers",
    load: () => import("./pages/CareersPage"),
  },
  {
    path: "/careers/:company/jobs/:slug",
    area: "public",
    title: "Job details",
    load: () => import("./pages/JobDetailPage"),
  },
];
