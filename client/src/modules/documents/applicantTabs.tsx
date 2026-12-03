import type { ApplicantTab } from "@/app/registry-types";
import type { ApplicationDetail } from "@/api/hooks/applications";
import { DocumentsTab } from "./DocumentsTab";

/** Tab 5 of the applicant card, slot 70 (CONTRACTS section 11). Panel members hold `documents.view`. */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "documents",
    label: "Documents",
    order: 70,
    permission: "documents.view",
    Component: ({ company, application }) => (
      <DocumentsTab company={company} application={application as unknown as ApplicationDetail} />
    ),
  },
];
