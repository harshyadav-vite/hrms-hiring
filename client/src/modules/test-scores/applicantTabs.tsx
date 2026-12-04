import type { ApplicantTab } from "@/app/registry-types";
import { ScoreTab } from "./components/ScoreTab";

/**
 * The drawer's `assessment` tab (order 50, CONTRACTS section 11). No company-level key gates it: the
 * panel holds `assessments.view` per job, and the server answers 403/404 for anyone else.
 */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "assessment",
    label: "Test score",
    order: 50,
    Component: ({ company, applicationId, application }) => (
      <ScoreTab
        company={company}
        applicationId={applicationId}
        candidateName={String(application.candidateName ?? "")}
      />
    ),
  },
];
