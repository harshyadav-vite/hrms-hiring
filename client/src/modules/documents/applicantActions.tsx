import type { ApplicantAction } from "@/app/registry-types";
import type { ApplicationRow } from "@/api/hooks/applications";
import { RequestDialog } from "./RequestDialog";

const asRow = (a: unknown) => a as ApplicationRow;

/**
 * "Request documents" (single and bulk). Eligibility here is only what the row says (open and in the
 * Interview stage); the dialog asks the server for the full H06 answer (Qualified with a score in the
 * last round, nothing already open) and shows its reason.
 */
export const applicantActions: ApplicantAction[] = [
  {
    id: "request-documents",
    label: "Request documents",
    order: 60,
    permission: "documents.request",
    sendsEmailType: "documents_requested",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.isOpen) return "Only an open application can be asked for documents";
      return row.stage === "interview"
        ? true
        : "Documents can be requested once the candidate is in the Interview stage";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <RequestDialog
        company={company}
        rows={[asRow(application)]}
        onDone={() => onDone()}
        onClose={onClose}
      />
    ),
    Bulk: ({ company, selection, rows, onDone, onClose }) => (
      <RequestDialog
        company={company}
        rows={rows.map(asRow)}
        selection={selection}
        onDone={(r) => r && onDone(r)}
        onClose={onClose}
      />
    ),
  },
];
