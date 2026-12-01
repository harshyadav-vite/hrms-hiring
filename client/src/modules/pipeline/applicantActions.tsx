import type { ApplicantAction } from "@/app/registry-types";
import { MoveBulk, MoveSingle } from "./actions/MoveDialog";
import { RejectDialog } from "./actions/RejectDialog";
import { RestoreSingle } from "./actions/RestoreDialog";
import { TagDialog } from "./actions/TagDialog";
import { asRow, isPreInterview } from "./components/bits";

/**
 * U16's own applicant actions (CONTRACTS 9.5). Eligibility reads the row's `can` flags (set by the
 * server per job, so a panel seat never grants a role action) and the stage. A string result is the
 * reason shown beside the disabled button.
 */
export const applicantActions: ApplicantAction[] = [
  {
    id: "move",
    label: "Move",
    order: 10,
    permission: "applications.move",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.can.move) return "You cannot move applications on this job";
      return isPreInterview(row.stage)
        ? true
        : "Only applications before the interview can be moved by hand";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <MoveSingle
        company={company}
        application={asRow(application)}
        onDone={onDone}
        onClose={onClose}
      />
    ),
    Bulk: ({ company, selection, rows, onDone, onClose }) => (
      <MoveBulk
        company={company}
        selection={selection}
        rows={rows.map(asRow)}
        onDone={onDone}
        onClose={onClose}
      />
    ),
  },
  {
    id: "reject",
    label: "Reject",
    order: 20,
    permission: "applications.reject",
    sendsEmailType: "rejection",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.can.reject) return "You cannot reject applications on this job";
      return row.isOpen ? true : "Only an open application can be rejected";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <RejectDialog
        company={company}
        rows={[asRow(application)]}
        onDone={() => onDone()}
        onClose={onClose}
      />
    ),
    Bulk: ({ company, selection, rows, onDone, onClose }) => (
      <RejectDialog
        company={company}
        rows={rows.map(asRow)}
        selection={selection}
        onDone={(r) => r && onDone(r)}
        onClose={onClose}
      />
    ),
  },
  {
    id: "restore",
    label: "Restore",
    order: 30,
    permission: "applications.restore",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.can.restore) return "Only an HR admin can restore an application";
      return row.stage === "rejected" ? true : "Only a rejected application can be restored";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <RestoreSingle
        company={company}
        application={asRow(application)}
        onDone={onDone}
        onClose={onClose}
      />
    ),
  },
  {
    id: "tag",
    label: "Add tag",
    order: 40,
    permission: "applications.tags",
    eligible: (a) => (asRow(a).can.tags ? true : "You cannot tag applications on this job"),
    Single: ({ company, application, onDone, onClose }) => (
      <TagDialog
        company={company}
        rows={[asRow(application)]}
        onDone={() => onDone()}
        onClose={onClose}
      />
    ),
    Bulk: ({ company, selection, rows, onDone, onClose }) => (
      <TagDialog
        company={company}
        rows={rows.map(asRow)}
        selection={selection}
        onDone={(r) => r && onDone(r)}
        onClose={onClose}
      />
    ),
  },
];
