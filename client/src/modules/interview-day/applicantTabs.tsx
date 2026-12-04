import type { ApplicantTab } from "@/app/registry-types";
import { DecisionsTab } from "./components/DecisionsTab";

/**
 * The drawer's decisions tab (order 60, after Assessment, before Documents; CONTRACTS section 11).
 * Panel members hold interviews.view by role; the server decides per job what they may read.
 */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "decisions",
    label: "Decisions",
    order: 60,
    permission: "interviews.view",
    Component: ({ company, applicationId }) => (
      <DecisionsTab company={company} applicationId={applicationId} />
    ),
  },
];
