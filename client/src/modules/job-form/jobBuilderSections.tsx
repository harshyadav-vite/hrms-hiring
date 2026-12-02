import type { JobBuilderSection } from "@/app/registry-types";
import { FormTab, FormTabPreview } from "./FormTab";

// CONTRACTS 9.5: tab 2 of the job builder. The host (U12, modules/jobs/builder/sectionRegistry.ts) finds
// this file with import.meta.glob and renders `Component`, and `Preview` beside it.
export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "application-form",
    tab: "form",
    order: 10,
    title: "Application form",
    permission: "forms.edit",
    Component: FormTab,
    Preview: FormTabPreview,
  },
];
