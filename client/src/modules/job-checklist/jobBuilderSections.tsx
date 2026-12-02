import type { JobBuilderSection } from "@/app/registry-types";
import { ChecklistTab, ChecklistTabPreview } from "./ChecklistTab";

// CONTRACTS 9.5: tab 5 of the job builder (team only; candidates never see this tab).
export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "document-checklist",
    tab: "documents",
    order: 10,
    title: "Documents",
    permission: "checklists.manage",
    Component: ChecklistTab,
    Preview: ChecklistTabPreview,
  },
];
