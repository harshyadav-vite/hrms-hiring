import { useOtherApplications, type ApplicationDetail } from "@/api/hooks/applications";
import { formatDate } from "@/shared/utils/format";

const HEADINGS = ["Company", "Job", "Application no.", "Stage", "Applied on"];

/**
 * The candidate's applications in every company (G02, AS-04): company, job, number, stage and
 * applied date only. Rows are plain text on purpose: the server sends no id, and a record of
 * another company must never be linked from here.
 */
export function OtherApplicationsTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const query = useOtherApplications(company, application.id);
  if (query.isLoading)
    return (
      <p className="text-sm text-ink-3" role="status" aria-live="polite">
        Loading other applications…
      </p>
    );
  if (query.isError) return <p role="alert">The other applications could not be loaded.</p>;
  const rows = query.data ?? [];
  if (rows.length === 0)
    return (
      <p className="text-sm text-ink-3">This candidate has no other applications in any company.</p>
    );
  return (
    <div className="flex flex-col gap-2">
      <p className="m-0 text-xs text-ink-3">
        Company, job, stage and date only. Other companies' records are not opened from here.
      </p>
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">Other applications by {application.candidateName}</caption>
        <thead>
          <tr className="text-left text-xs text-ink-3">
            {HEADINGS.map((h) => (
              <th key={h} scope="col" className="py-1 pr-2">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.companySlug}-${r.number}`} className="border-t border-line align-top">
              <td className="py-1 pr-2">{r.companyName}</td>
              <td className="py-1 pr-2">{r.jobTitle}</td>
              <td className="py-1 pr-2 font-mono text-xs">{r.number}</td>
              <td className="py-1 pr-2">{r.stageLabel}</td>
              <td className="py-1 whitespace-nowrap">{formatDate(r.appliedAt)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
