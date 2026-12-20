import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { PageHeader } from "@/shared/components/PageHeader";
import { ApplicantsGrid } from "../components/ApplicantsGrid";
import { registeredActions, registeredTabs } from "../registry";

/** The company-wide applicant grid (every job the user may see) with the drawer beside it (M02). */
export default function ApplicantsPage({
  tabs = registeredTabs,
  actions = registeredActions,
}: {
  tabs?: ApplicantTab[];
  actions?: ApplicantAction[];
} = {}) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Applicants"
        subtitle="Everyone who applied to the jobs you can see. Open a row to review, move or reject."
      />
      <ApplicantsGrid tabs={tabs} actions={actions} />
    </div>
  );
}
