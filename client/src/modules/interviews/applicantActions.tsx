import type { ApplicantAction, ApplicationRow as RegistryRow } from "@/app/registry-types";
import type { ApplicationRow } from "@/api/hooks/applications";
import type { BulkScheduleResult } from "@/api/hooks/interviews";
import { ScheduleBulkDialog } from "./components/ScheduleBulkDialog";
import { ScheduleSingleDialog } from "./components/ScheduleSingleDialog";

const asRow = (a: RegistryRow | ApplicationRow): ApplicationRow => a as unknown as ApplicationRow;

/** Scheduling starts from Shortlisted or a custom sub-stage; a second round from Interview (AS-13). */
function canSchedule(stage: string): boolean {
  return stage === "shortlisted" || stage === "interview" || stage.startsWith("custom:");
}

export const applicantActions: ApplicantAction[] = [
  {
    id: "schedule-interview",
    label: "Schedule interview",
    order: 15,
    permission: "interviews.manage",
    sendsEmailType: "interview_invitation",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.isOpen) return "Only an open application can be scheduled";
      return canSchedule(row.stage)
        ? true
        : "Interviews are scheduled from Shortlisted or a later screening step";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <ScheduleSingleDialog
        company={company}
        application={asRow(application)}
        onDone={onDone}
        onClose={onClose}
      />
    ),
    Bulk: ({ company, selection, rows, onDone, onClose }) => (
      <ScheduleBulkDialog
        company={company}
        selection={selection}
        rows={rows.map(asRow)}
        onDone={(r: BulkScheduleResult) => onDone(r)}
        onClose={onClose}
      />
    ),
  },
];
