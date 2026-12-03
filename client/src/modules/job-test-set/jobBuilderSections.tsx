import type { JobBuilderSection } from "@/app/registry-types";
import TestSetSection from "./TestSetSection";

// Tab 3 of the job builder (CONTRACTS 9.5). Team only, never shown to candidates, so no Preview.
// Anyone who may view a job's test set sees the section; the answer key and every editing control
// are gated inside it by what the server says the viewer may do on this job.
export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "test-set",
    tab: "test-set",
    order: 10,
    title: "Test set",
    permission: "assessments.view",
    Component: (p) => <TestSetSection {...p} />,
  },
];
