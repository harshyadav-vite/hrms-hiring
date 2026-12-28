import { Link } from "react-router";
import type { ApplicationDetail } from "@/api/hooks/applications";
import { useSentMessages } from "@/api/hooks/sentHistory";
import { usePermission } from "@/shared/auth";
import { StatusBadge } from "@/shared/status";
import { formatDateTime } from "@/shared/utils/format";

/**
 * Every email sent to this candidate (U17 serves `applications/<id>/messages`). Until that endpoint
 * exists the tab says so instead of failing.
 */
export function EmailsTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const canView = usePermission("messages.history.view");
  const messages = useSentMessages(company, application.id, undefined, canView);
  if (!canView)
    return <p className="text-sm text-ink-3">Your role cannot see the email history.</p>;
  if (messages.isLoading) return <p className="text-sm text-ink-3">Loading emails…</p>;
  if (messages.isError)
    return (
      <p className="text-sm text-ink-3" role="status">
        The email history is not available right now.
      </p>
    );
  const rows = messages.data ?? [];
  if (rows.length === 0)
    return <p className="text-sm text-ink-3">No emails have been sent to this candidate yet.</p>;
  return (
    <table className="w-full border-collapse text-sm">
      <caption className="sr-only">Emails sent to {application.candidateName}</caption>
      <thead>
        <tr className="text-left text-xs text-ink-3">
          <th scope="col" className="py-1 pr-2">
            When
          </th>
          <th scope="col" className="py-1 pr-2">
            Type
          </th>
          <th scope="col" className="py-1 pr-2">
            Subject
          </th>
          <th scope="col" className="py-1 pr-2">
            From
          </th>
          <th scope="col" className="py-1 pr-2">
            Sent by
          </th>
          <th scope="col" className="py-1">
            Status
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((m) => (
          <tr key={m.id} className="border-t border-line align-top">
            <td className="py-1 pr-2 whitespace-nowrap">
              {formatDateTime(m.sentAt ?? m.queuedAt)}
            </td>
            <td className="py-1 pr-2">{m.typeLabel}</td>
            <td className="py-1 pr-2">
              <Link
                className="text-brand-text"
                to={`/c/${company}/settings/send-log?message=${m.id}`}
              >
                {m.subject}
              </Link>
            </td>
            <td className="py-1 pr-2 break-all">{m.fromEmail}</td>
            <td className="py-1 pr-2">{m.triggeredBy}</td>
            <td className="py-1">
              <StatusBadge kind="message" value={m.state} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
