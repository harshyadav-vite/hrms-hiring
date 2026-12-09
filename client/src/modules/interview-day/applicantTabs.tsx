import type { ApplicantTab } from "@/app/registry-types";
import { DecisionsTab } from "./components/DecisionsTab";
import { SalaryTab } from "./components/SalaryTab";

/**
 * The drawer's decisions tab (order 60, after Assessment, before Documents; CONTRACTS section 11).
 * Panel members hold interviews.view by role; the server decides per job what they may read.
 * The salary tab (order 120, after the pipeline's last tab) is for HR admin only: salary.view.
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
  {
    id: "salary",
    label: "Salary",
    order: 120,
    permission: "salary.view",
    Component: ({ company, applicationId }) => (
      <SalaryTab company={company} applicationId={applicationId} />
    ),
  },
];
