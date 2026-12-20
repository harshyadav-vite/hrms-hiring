import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// Panel members hold interviews.view and reach the applicants they are scheduled with; the server
// scopes every row, so the screen is the same for them but shows only their own applicants.
const READ = ["applications.read", "interviews.view"];

export const routes: ModuleRoute[] = [
  {
    path: "applicants",
    area: "company",
    permission: READ,
    title: "Applicants",
    load: () => import("./pages/ApplicantsPage"),
  },
  {
    path: "applicants/:id",
    area: "company",
    permission: READ,
    title: "Applicant",
    load: () => import("./pages/ApplicantPage"),
  },
  {
    // Redirect to the job page (U52). Open to panel members too: the job page decides what they see.
    path: "jobs/:id/board",
    area: "company",
    permission: READ,
    title: "Pipeline board",
    load: () => import("./pages/JobBoardRedirect"),
  },
  {
    path: "settings/tags",
    area: "company",
    permission: "applications.tags.manage",
    title: "Applicant tags",
    load: () => import("./pages/TagsAdminPage"),
  },
];
