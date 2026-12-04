import type { JobBuilderSection } from "@/app/registry-types";
import PipelineStagesSection from "./PipelineStagesSection";

// Tab 6, between the offer template (order 20) and U12's settings block (order 50). Team only.
export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "pipeline-stages",
    tab: "offer-settings",
    order: 30,
    title: "Pipeline stages",
    permission: ["jobs.view", "stages.manage"],
    Component: (p) => <PipelineStagesSection {...p} />,
  },
];
