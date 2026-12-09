import type { ApplicantAction } from "@/app/registry-types";
import type { ApplicationRow } from "@/api/hooks/applications";
import { ReleaseDialog } from "./ReleaseDialog";

const asRow = (a: unknown) => a as ApplicationRow;

/**
 * "Release offer letter" (single only: a letter is made for one candidate at a time, after a
 * preview). The row only knows the stage; whether every document is verified is checked by the server
 * at preview and again at release, and its reason is shown in the dialog.
 */
export const applicantActions: ApplicantAction[] = [
  {
    id: "release-offer",
    label: "Release offer letter",
    order: 70,
    permission: "offers.release",
    sendsEmailType: "offer_letter",
    eligible: (a) => {
      const row = asRow(a);
      if (!row.isOpen) return "Only an open application can be sent an offer";
      return row.stage === "documents"
        ? true
        : "An offer can be released once the candidate is in the Documents stage with every document verified";
    },
    Single: ({ company, application, onDone, onClose }) => (
      <ReleaseDialog
        company={company}
        application={asRow(application)}
        onDone={() => onDone()}
        onClose={onClose}
      />
    ),
  },
];
