import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// The day sheet is readable with assessments.view (recruiter, hiring manager, HR admin); only
// holders of assessments.score get the inputs (the server decides per job).
export const routes: ModuleRoute[] = [
  {
    path: "interviews/day/:batchId/scores",
    area: "company",
    permission: "assessments.view",
    title: "Test scores",
    load: () => import("./pages/ScoreGridPage"),
  },
];
