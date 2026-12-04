import type { ApplicantTab } from "@/app/registry-types";
import { InterviewsTab } from "./components/InterviewsTab";

/** The drawer's interviews tab (order 40, between Resume and Assessment; CONTRACTS section 11). */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "interviews",
    label: "Interviews",
    order: 40,
    permission: "interviews.view",
    Component: ({ company, applicationId }) => (
      <InterviewsTab company={company} applicationId={applicationId} />
    ),
  },
];
