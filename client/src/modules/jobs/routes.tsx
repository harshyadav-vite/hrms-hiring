import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "jobs",
    area: "company",
    permission: "jobs.view",
    title: "Jobs",
    load: () => import("./pages/JobsPage"),
  },
  {
    path: "jobs/:id/build",
    area: "company",
    permission: "jobs.view",
    title: "Job builder",
    load: () => import("./pages/JobBuilderPage"),
  },
  {
    path: "settings/rehire-defaults",
    area: "company",
    permission: "jobs.defaults.manage",
    title: "Rehire defaults",
    load: () => import("./pages/RehireDefaultsPage"),
  },
  {
    // Company comes from ?company=<slug>: print routes live outside /c/:company. The server checks
    // jobs.view on every request the page makes.
    path: "/print/jobs/:id/poster",
    area: "print",
    title: "Job poster",
    load: () => import("./pages/JobPosterPage"),
  },
];
