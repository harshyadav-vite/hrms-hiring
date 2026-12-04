import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
// Panel members hold interviews.view by role; every action on these screens is gated by what the
// server says the viewer may do (per job), never by role names.
export const routes: ModuleRoute[] = [
  {
    path: "interviews/day/:batchId",
    area: "company",
    permission: "interviews.view",
    title: "Interview day",
    load: () => import("./pages/InterviewDayPage"),
  },
  {
    path: "interviews/:id/packet",
    area: "company",
    permission: "interviews.view",
    title: "Interview packet",
    load: () => import("./pages/PacketPage"),
  },
];
