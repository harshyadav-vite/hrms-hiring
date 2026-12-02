import type { JobBuilderSection, JobBuilderSectionProps } from "@/app/registry-types";
import type { JobDetail } from "@/api/hooks/jobs";
import DetailsSection from "./sections/DetailsSection";
import PanelSection from "./sections/PanelSection";
import SettingsSection from "./sections/SettingsSection";

// U12's own sections (CONTRACTS 9.5). The host is builder/sectionRegistry.ts; this file is found by
// the same glob as every other module's. The registry types `job` loosely (a placeholder until
// api/hooks/jobs.ts existed); the host always passes the real JobDetail.
const asJob = (p: JobBuilderSectionProps): JobDetail => p.job as JobDetail;

export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "details",
    tab: "details",
    order: 10,
    title: "Job details",
    Component: (p) => <DetailsSection {...p} job={asJob(p)} />,
  },
  {
    id: "panel",
    tab: "panel",
    order: 10,
    title: "Panel, score scale and rounds",
    Component: (p) => <PanelSection {...p} job={asJob(p)} />,
  },
  {
    id: "settings",
    tab: "offer-settings",
    order: 50,
    title: "Settings",
    Component: (p) => <SettingsSection {...p} job={asJob(p)} />,
  },
];
