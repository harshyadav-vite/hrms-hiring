import { Alert, Button } from "@mui/material";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useHealth, type DiskUsage, type HealthSnapshot } from "@/api/hooks/ops";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { Icon } from "@/shared/components/feedback";
import { formatDateTime, formatNumber, formatTime } from "@/shared/utils/format";
import { Facts, HealthCard, StatusChip } from "../components";
import { jobLabel } from "../labels";
import { formatAge, formatBytes } from "../format";

const QUEUE_NAMES = ["default", "heavy", "beat"];

function diskText(label: string, d: DiskUsage | null | undefined): [string, string] | null {
  if (!d) return null;
  return [label, `${formatBytes(d.freeBytes)} free of ${formatBytes(d.totalBytes)} (${d.usedPercent}% used)`];
}

function Cards({ s }: { s: HealthSnapshot }) {
  const db = s.database;
  const disks = [diskText("Backup folder", s.disk.backupDir), diskText("Log folder", s.disk.logDir)];
  const diskRows = disks.filter((r): r is [string, string] => r !== null);
  const diskStatus = [s.disk.backupDir, s.disk.logDir].some((d) => d && d.usedPercent >= 90)
    ? "late"
    : s.disk.status;
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
      <HealthCard id="db" title="Database" status={db.status}>
        <Facts
          rows={[
            ["Total size", formatBytes(db.sizeBytes)],
            ["Stored documents", formatNumber(db.documents?.count ?? 0)],
            ["Documents size", formatBytes(db.documents?.totalBytes ?? 0)],
          ]}
        />
      </HealthCard>

      <HealthCard id="redis" title="Message queue (Redis)" status={s.redis.status}>
        {s.redis.status === "ok" ? (
          <Facts
            rows={QUEUE_NAMES.map((q): [string, string] => [
              `Waiting in "${q}"`,
              formatNumber(s.redis.queues[q] ?? 0),
            ])}
          />
        ) : (
          <p className="m-0">
            The message queue cannot be reached. The app keeps working; queued emails and jobs resume when it is
            back.
          </p>
        )}
      </HealthCard>

      <HealthCard id="worker" title="Background worker" status={s.workers.status}>
        <Facts
          rows={[
            ["Workers running", formatNumber(s.workers.count ?? 0)],
            ["Worker names", s.workers.nodes && s.workers.nodes.length ? s.workers.nodes.join(", ") : "—"],
          ]}
        />
      </HealthCard>

      <HealthCard id="beat" title="Scheduler" status={s.beat.status}>
        <Facts
          rows={[
            ["Last scheduled run", s.beat.lastRunAt ? formatDateTime(s.beat.lastRunAt) : "—"],
            ["Time since", formatAge(s.beat.ageSeconds)],
          ]}
        />
      </HealthCard>

      <HealthCard id="messages" title="Outgoing messages (24 h)" status={s.messages.status}>
        <Facts
          rows={[
            ["Queued or sending", formatNumber(s.messages.queued ?? 0)],
            ["Failed", formatNumber(s.messages.failed ?? 0)],
            ["Sent", formatNumber(s.messages.sent ?? 0)],
          ]}
        />
      </HealthCard>

      <HealthCard id="backup" title="Last backup" status={s.backup.status}>
        <Facts
          rows={[
            ["File", s.backup.file ?? "—"],
            ["Size", formatBytes(s.backup.bytes)],
            ["Taken", s.backup.at ? formatDateTime(s.backup.at) : "—"],
            ["Age", s.backup.ageHours != null ? `${s.backup.ageHours} h` : "—"],
            ["Checked after writing", s.backup.verified ? "Yes" : "—"],
            ["Files kept", formatNumber(s.backup.filesKept ?? 0)],
          ]}
        />
        {s.backup.error ? <p className="m-0 mt-2 text-danger">{s.backup.error}</p> : null}
      </HealthCard>

      <HealthCard id="office" title="LibreOffice (offer letters)" status={s.libreoffice.status} />

      <HealthCard id="disk" title="Disk space" status={diskStatus}>
        {diskRows.length ? <Facts rows={diskRows} /> : <p className="m-0">Not configured.</p>}
      </HealthCard>

      <HealthCard
        id="events"
        title="Activity log storage"
        status={s.eventPartitions.status}
      >
        <Facts
          rows={[
            ["Months stored", formatNumber(s.eventPartitions.partitions?.length ?? 0)],
            [
              "Missing",
              s.eventPartitions.missing && s.eventPartitions.missing.length
                ? s.eventPartitions.missing.join(", ")
                : "None",
            ],
          ]}
        />
      </HealthCard>

      <HealthCard id="top-tables" title="Largest tables" wide>
        {db.topTables && db.topTables.length ? (
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">The ten largest tables by total size</caption>
            <thead>
              <tr className="text-left text-ink-3">
                <th scope="col" className="py-1 pr-3 font-medium">
                  Table
                </th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">
                  Size
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  Rows (estimate)
                </th>
              </tr>
            </thead>
            <tbody>
              {db.topTables.map((t) => (
                <tr key={t.name} className="border-t border-line">
                  <td className="py-1 pr-3 font-mono text-xs">{t.name}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{formatBytes(t.bytes)}</td>
                  <td className="py-1 text-right tabular-nums">{formatNumber(t.rows)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="m-0">No table information available.</p>
        )}
      </HealthCard>

      <HealthCard
        id="failed"
        title="Failed background jobs"
        status={(s.jobs.openFailedJobs ?? 0) > 0 ? "open" : "ok"}
        statusLabel={
          (s.jobs.openFailedJobs ?? 0) > 0 ? `${s.jobs.openFailedJobs} open` : "None open"
        }
        wide
      >
        {s.jobs.failedJobs && s.jobs.failedJobs.length ? (
          <ul className="m-0 list-none p-0">
            {s.jobs.failedJobs.map((j) => (
              <li key={j.id} className="border-t border-line py-1 first:border-t-0">
                <span className="font-semibold text-ink-1" title={j.taskName}>{jobLabel(j.taskName)}</span>{" "}
                <span className="text-ink-3">{formatDateTime(j.failedAt)}</span>
                <div className="truncate text-ink-3">{j.error}</div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="m-0">Nothing needs attention.</p>
        )}
        <p className="m-0 mt-2">
          <Link to="/admin/jobs-runs" className="text-brand-text">
            Open background jobs
          </Link>
        </p>
      </HealthCard>

      <HealthCard id="runs" title="Latest 20 background jobs" wide>
        {s.jobs.recentRuns && s.jobs.recentRuns.length ? (
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">The 20 most recent background job runs</caption>
            <thead>
              <tr className="text-left text-ink-3">
                <th scope="col" className="py-1 pr-3 font-medium">
                  Job
                </th>
                <th scope="col" className="py-1 pr-3 font-medium">
                  Result
                </th>
                <th scope="col" className="py-1 pr-3 font-medium">
                  Started
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  Took
                </th>
              </tr>
            </thead>
            <tbody>
              {s.jobs.recentRuns.map((r) => (
                <tr key={r.id} className="border-t border-line">
                  <td className="py-1 pr-3" title={r.name}>
                    {jobLabel(r.name)}
                  </td>
                  <td className="py-1 pr-3">
                    <StatusChip status={r.state} />
                  </td>
                  <td className="py-1 pr-3 tabular-nums">{formatDateTime(r.startedAt)}</td>
                  <td className="py-1 text-right tabular-nums">
                    {r.durationSeconds != null ? formatAge(r.durationSeconds) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="m-0">No job has run yet.</p>
        )}
      </HealthCard>
    </div>
  );
}

export default function SystemHealthPage() {
  const health = useHealth();
  const [announce, setAnnounce] = useState("");
  const updatedAt = health.dataUpdatedAt;

  // Tell screen readers (politely) when fresh numbers arrive: "Updated 02:31 PM".
  useEffect(() => {
    if (updatedAt) setAnnounce(`Updated ${formatTime(new Date(updatedAt))}`);
  }, [updatedAt]);

  return (
    <div>
      <PageHeader
        title="System health"
        subtitle="Database, queues, workers, backups and background jobs. Refreshes every minute."
        actions={
          <div className="flex items-center gap-2">
            <span aria-live="polite" role="status" className="text-xs text-ink-3">
              {announce}
            </span>
            <Button
              variant="outlined"
              startIcon={<Icon name="RefreshCw" size={15} decorative />}
              disabled={health.isFetching}
              onClick={() => void health.refetch()}
            >
              {health.isFetching ? "Refreshing…" : "Refresh"}
            </Button>
          </div>
        }
      />
      {health.isError ? (
        <Alert severity="error" role="alert">
          Could not load the system health. Check that the server is running, then refresh.
        </Alert>
      ) : health.data ? (
        <>
          <p className="m-0 mb-3 text-xs text-ink-3">
            Version {health.data.app.version} · {health.data.app.environment}
          </p>
          <Cards s={health.data} />
        </>
      ) : (
        <p role="status" className="text-ink-3">
          Loading system health…
        </p>
      )}
    </div>
  );
}
