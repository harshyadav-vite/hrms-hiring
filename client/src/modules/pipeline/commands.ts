import type { ModuleCommand } from "@/app/registry-types";

export const commands: ModuleCommand[] = [
  {
    id: "pipeline.applicants",
    label: "Go to Applicants",
    to: "applicants",
    permission: "applications.read",
  },
];
