import type { ApplicationDetail } from "@/api/hooks/applications";
import { HistoryTimeline, useHistory } from "@/shared/components/history";

/** Stage changes, notes and tags in plain language (generic endpoint `/history/application/<id>`). */
export function HistoryTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const history = useHistory(`/history/application/${application.id}`, { company });
  if (history.isLoading) return <p className="text-sm text-ink-3">Loading history…</p>;
  if (history.isError) return <p role="alert">The history could not be loaded.</p>;
  return <HistoryTimeline items={history.data ?? []} />;
}
