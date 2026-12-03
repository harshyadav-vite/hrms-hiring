import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// Panel members hold interviews.view; the server shows them only the jobs they sit on.
export const routes: ModuleRoute[] = [
  {
    path: "interviews",
    area: "company",
    permission: "interviews.view",
    title: "Interviews",
    load: () => import("./pages/InterviewsPage"),
  },
];
