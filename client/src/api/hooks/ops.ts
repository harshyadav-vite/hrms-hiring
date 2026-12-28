import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Admin (technical admin) endpoints of the ops app. Keys follow AS-43: [domain, company, kind, ...]
// with domain "admin" and "global" (null in list keys) in the company slot.

export type ProbeStatus = string;

export interface TableSize {
  name: string;
  bytes: number;
  rows: number;
}

export interface JobRunRow {
  id: string;
  name: string;
  state: "running" | "ok" | "failed";
  startedAt: string | null;
  finishedAt: string | null;
  durationSeconds: number | null;
  counts: Record<string, unknown>;
  error: string;
}

export type FailedJobStatus = "open" | "retry_pending" | "retried" | "resolved";

export interface FailedJobRow {
  id: string;
  taskName: string;
  taskId: string;
  args: Record<string, unknown>;
  error: string;
  failedAt: string | null;
  retriedAt: string | null;
  resolvedAt: string | null;
  status: FailedJobStatus;
}

export interface DiskUsage {
  freeBytes: number;
  totalBytes: number;
  usedPercent: number;
}

export interface HealthSnapshot {
  generatedAt: string;
  app: { version: string; environment: string };
  database: {
    status: ProbeStatus;
    sizeBytes?: number;
    topTables?: TableSize[];
    documents?: { count: number; totalBytes: number };
  };
  eventPartitions: { status: ProbeStatus; partitions?: string[]; missing?: string[] };
  redis: { status: ProbeStatus; queues: Record<string, number> };
  workers: { status: ProbeStatus; count?: number; nodes?: string[] };
  beat: { status: ProbeStatus; lastRunAt?: string | null; ageSeconds?: number | null };
  messages: {
    status: ProbeStatus;
    queued?: number;
    failed?: number;
    sent?: number;
    windowHours?: number;
  };
  jobs: {
    status: ProbeStatus;
    recentRuns?: JobRunRow[];
    openFailedJobs?: number;
    failedJobs?: FailedJobRow[];
  };
  backup: {
    status: ProbeStatus;
    file?: string | null;
    bytes?: number | null;
    at?: string | null;
    ageHours?: number | null;
    seconds?: number | null;
    verified?: boolean;
    error?: string;
    filesKept?: number;
  };
  libreoffice: { status: ProbeStatus };
  disk: { status: ProbeStatus; backupDir?: DiskUsage | null; logDir?: DiskUsage | null };
}

export const opsKeys = {
  all: ["admin", "global"] as const,
  health: ["admin", "global", "detail", "/admin/health"] as const,
};

/** Auto-refreshed every minute while the tab is visible (no websockets, A03). */
export const HEALTH_REFRESH_MS = 60_000;

export function useHealth(enabled = true) {
  return useQuery({
    queryKey: opsKeys.health,
    enabled,
    // A background poll must not keep an idle session alive (AS-55).
    queryFn: async ({ signal }) =>
      (
        await api.get<HealthSnapshot>("/admin/health", {
          signal,
          headers: { "X-HRMS-Background": "1" },
        })
      ).data,
    refetchInterval: HEALTH_REFRESH_MS,
    refetchIntervalInBackground: false,
    staleTime: 0,
  });
}

/** List grids of the admin domain are keyed [admin, null, "list", ...]. */
const LIST_PREFIX = ["admin", null] as const;

export function useRetryFailedJob() {
  const qc = useQueryClient();
  return useIdempotentMutation<string, FailedJobRow>({
    mutationFn: async (id, ctx) =>
      (
        await api.post<FailedJobRow>(`/admin/failed-jobs/${id}/retry`, undefined, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: [...LIST_PREFIX] });
      void qc.invalidateQueries({ queryKey: [...opsKeys.all] });
    },
  });
}

export function useResolveFailedJob() {
  const qc = useQueryClient();
  return useIdempotentMutation<{ id: string; reason: string }, FailedJobRow>({
    mutationFn: async ({ id, reason }, ctx) =>
      (
        await api.post<FailedJobRow>(
          `/admin/failed-jobs/${id}/resolve`,
          { reason },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: [...LIST_PREFIX] });
      void qc.invalidateQueries({ queryKey: [...opsKeys.all] });
    },
  });
}

/** Event log row (the payload arrives as a JSON string so keys keep their stored spelling). */
export interface EventRow {
  id: string;
  occurredAt: string | null;
  companyId: string | null;
  companyCode: string | null;
  actorId: string | null;
  actorLabel: string;
  eventType: string;
  summary: string;
  subjectType: string;
  subjectId: string | null;
  source: string;
  isPrivileged: boolean;
  ip: string | null;
  requestId: string;
  payloadJson: string;
}
