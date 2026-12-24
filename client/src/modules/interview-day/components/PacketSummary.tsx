import type { PacketPayload } from "@/api/hooks/interviews";
import { ToneChip } from "@/shared/components/chips";
import { AttendanceControl } from "./AttendanceToggle";
import { formatDate, formatExperience, formatTime } from "@/shared/utils/format";

const MODE = { in_person: "In person", virtual: "Virtual" } as const;

/**
 * Name, job, experience, current employer, slot and contact (masked per viewer). Whoever holds
 * interviews.attendance marks Present or Absent right here.
 */
export function PacketSummary({ packet, company }: { packet: PacketPayload; company: string }) {
  const { summary, interview } = packet;
  return (
    <section aria-label="Candidate summary" className="rounded border border-line bg-surface p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="m-0 text-lg font-semibold">{summary.candidateName}</h2>
        <span className="font-mono text-xs text-ink-3">{summary.number}</span>
        <ToneChip tone="info" label={summary.stageLabel} />
        {interview?.attendance === "present" ? <ToneChip tone="success" label="Present" /> : null}
        {interview?.attendance === "absent" ? <ToneChip tone="danger" label="Absent" /> : null}
      </div>
      {interview && packet.canAttend ? (
        <div className="mt-3">
          <AttendanceControl
            company={company}
            interviewId={interview.id}
            candidateName={summary.candidateName}
            attendance={interview.attendance}
            isOpen={summary.isOpen}
            state={interview.state}
            canMark
          />
        </div>
      ) : null}
      <dl className="m-0 mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-ink-3">Role</dt>
        <dd className="m-0">{summary.jobTitle}</dd>
        <dt className="text-ink-3">Experience</dt>
        <dd className="m-0">
          {summary.experience
            ? formatExperience(summary.experience.years, summary.experience.months)
            : "—"}
        </dd>
        <dt className="text-ink-3">Current employer</dt>
        <dd className="m-0">{summary.currentEmployer || "—"}</dd>
        <dt className="text-ink-3">Email</dt>
        <dd className="m-0 break-all">{summary.email || "—"}</dd>
        <dt className="text-ink-3">Phone</dt>
        <dd className="m-0">{summary.phone || "—"}</dd>
        {interview ? (
          <>
            <dt className="text-ink-3">Slot</dt>
            <dd className="m-0">
              {interview.roundName}: {formatDate(interview.startsAt)}{" "}
              {formatTime(interview.startsAt)} ({interview.durationMinutes} min,{" "}
              {MODE[interview.mode]}
              {interview.venue ? `, ${interview.venue}` : ""})
            </dd>
          </>
        ) : null}
      </dl>
      {summary.contactMasked ? (
        <p className="m-0 mt-2 text-xs text-ink-3">Contact details are masked for your role.</p>
      ) : null}
      {packet.salaryForwarded ? (
        <p className="m-0 mt-2 text-sm" data-testid="salary-forwarded">
          Salary forwarded to HR admin on {formatDate(packet.salaryForwarded.forwardedAt)} by{" "}
          {packet.salaryForwarded.forwardedBy}
        </p>
      ) : null}
    </section>
  );
}
