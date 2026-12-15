import { Chip } from "@mui/material";
import { useMemo } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useAddTag,
  useApplication,
  useRemoveTag,
  type ApplicationDetail,
} from "@/api/hooks/applications";
import { Icon } from "@/shared/components/feedback";
import { formatDate, formatDateTime } from "@/shared/utils/format";
import { KnockoutFlags, StageChip } from "../components/bits";
import { TagInput } from "../components/TagInput";

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-ink-3">{label}</dt>
      <dd className="m-0 text-sm">{children}</dd>
    </div>
  );
}

function plain(v: unknown): string | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "string" || typeof v === "number") return String(v);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return null;
}

/** Other units' summary dicts (latest score, next interview …): plain values only, one line each. */
function SummaryBlocks({ summary }: { summary: Record<string, unknown> }) {
  const blocks = useMemo(
    () =>
      Object.entries(summary)
        .map(([name, value]) => ({
          name,
          lines:
            value && typeof value === "object"
              ? Object.entries(value as Record<string, unknown>)
                  .map(([k, v]) => ({ k, v: plain(v) }))
                  .filter((l): l is { k: string; v: string } => l.v !== null)
              : [],
        }))
        .filter((b) => b.lines.length > 0),
    [summary],
  );
  if (blocks.length === 0) return null;
  return (
    <section aria-label="Summary" className="grid grid-cols-2 gap-3 rounded border border-line p-3">
      {blocks.flatMap((b) =>
        b.lines.map((l) => (
          <Item key={`${b.name}.${l.k}`} label={humanize(`${b.name} ${l.k}`)}>
            {l.v}
          </Item>
        )),
      )}
    </section>
  );
}

function humanize(key: string): string {
  const spaced = key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_.-]+/g, " ")
    .trim()
    .toLowerCase();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function OverviewTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const live = useApplication(company, application.id).data ?? application;
  const add = useAddTag(company, live.id);
  const remove = useRemoveTag(company, live.id);

  return (
    <div className="flex flex-col gap-4">
      <dl className="m-0 grid grid-cols-2 gap-3">
        <Item label="Candidate">{live.candidateName}</Item>
        <Item label="Stage">
          <StageChip stage={live.stage} label={live.stageLabel} />
        </Item>
        <Item label="Email">
          <span className="break-all">{live.email}</span>
        </Item>
        <Item label="Phone">{live.phone || "—"}</Item>
        <Item label="Job">{live.jobTitle}</Item>
        <Item label="Department">{live.departmentName}</Item>
        <Item label="Applied on">{formatDate(live.appliedAt)}</Item>
        <Item label="Candidate sees">{live.candidateStatus}</Item>
      </dl>
      {live.contactMasked ? (
        <p className="m-0 flex items-center gap-1 text-xs text-ink-3">
          <Icon name="EyeOff" size={13} decorative />
          Contact details are masked for your role.
        </p>
      ) : null}
      {live.knockoutFlags.length > 0 ? (
        <section aria-label="Knockout flags" className="rounded border border-line p-3">
          <KnockoutFlags flags={live.knockoutFlags} />
          <p className="m-0 mt-1 text-xs text-ink-3">
            A knockout is a flag for you to read. Nothing is rejected automatically.
          </p>
        </section>
      ) : null}
      {live.rejection ? (
        <section aria-label="Rejection" className="rounded border border-line p-3 text-sm">
          <strong>Rejected: {live.rejection.reason}</strong>
          {live.rejection.comment ? <p className="m-0 mt-1">{live.rejection.comment}</p> : null}
          <p className="m-0 mt-1 text-xs text-ink-3">
            {live.rejection.by}
            {live.rejection.at ? ` · ${formatDateTime(live.rejection.at)}` : ""}
            {live.stageBeforeRejectionLabel ? ` · was in ${live.stageBeforeRejectionLabel}` : ""}
          </p>
        </section>
      ) : null}
      <section aria-label="Tags" className="flex flex-col gap-2">
        <h3 className="m-0 text-sm font-semibold">Tags</h3>
        <div className="flex flex-wrap items-center gap-1">
          {live.tags.length === 0 ? <span className="text-sm text-ink-3">No tags</span> : null}
          {live.tags.map((t) => (
            <Chip
              key={t.id}
              size="small"
              label={t.active === false ? `${t.name} (switched off)` : t.name}
              {...(t.active === false ? { variant: "outlined" as const } : {})}
              {...(live.can.tags
                ? {
                    onDelete: () =>
                      remove.mutate(
                        { tagId: t.id },
                        { onError: (e) => toastApiError(e, "The tag could not be removed.") },
                      ),
                    deleteIcon: <span aria-label={`Remove tag ${t.name}`}>×</span>,
                  }
                : {})}
            />
          ))}
        </div>
        {live.can.tags ? (
          <TagInput
            company={company}
            busy={add.isPending}
            onAdd={(name) =>
              add.mutate(
                { name },
                {
                  onSuccess: () => toast.success(`Added tag "${name}"`),
                  onError: (e) => toastApiError(e, "The tag could not be added."),
                },
              )
            }
          />
        ) : null}
      </section>
      <SummaryBlocks summary={live.summary} />
    </div>
  );
}
