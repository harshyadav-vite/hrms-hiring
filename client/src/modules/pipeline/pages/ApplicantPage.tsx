import { useCallback } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import type { ApplicantAction, ApplicantTab } from "@/app/registry-types";
import { useApplication } from "@/api/hooks/applications";
import { useCompany } from "@/shared/auth";
import { PageHeader } from "@/shared/components/PageHeader";
import { ApplicantPanel } from "../components/ApplicantPanel";
import { useApplicantKeys } from "../hooks/useApplicantKeys";
import { registeredActions, registeredTabs } from "../registry";

/**
 * `/applicants/:id`: the same card as the drawer on a full page. The applicant number is in the page
 * title (and so in the browser tab). J / K walk the grid's order when the grid was open before.
 */
export default function ApplicantPage({
  tabs = registeredTabs,
  actions = registeredActions,
}: {
  tabs?: ApplicantTab[];
  actions?: ApplicantAction[];
} = {}) {
  const { slug: company } = useCompany();
  const { id } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? undefined;
  const query = useApplication(company, id);
  const application = query.data;

  const setTab = useCallback(
    (next: string) =>
      setParams(
        (prev) => {
          const out = new URLSearchParams(prev);
          out.set("tab", next);
          return out;
        },
        { replace: true },
      ),
    [setParams],
  );
  const { onNext, onPrevious } = useApplicantKeys({
    company,
    currentId: id,
    go: (next) => navigate(`/c/${company}/applicants/${next}`, { replace: true }),
  });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title={application ? `${application.number} · ${application.candidateName}` : "Applicant"}
        breadcrumbs={[
          { label: "Applicants", to: `/c/${company}/applicants` },
          { label: application?.number ?? "Applicant" },
        ]}
      />
      {id ? (
        <div className="min-h-0 flex-1 rounded border border-line bg-surface">
          <ApplicantPanel
            key={id}
            company={company}
            applicationId={id}
            variant="page"
            {...(tab ? { tab } : {})}
            onTabChange={setTab}
            onPrevious={onPrevious}
            onNext={onNext}
            tabs={tabs}
            actions={actions}
          />
        </div>
      ) : null}
    </div>
  );
}
