import { useEffect, useRef } from "react";
import type { ApplicantAction, ApplicationRow as RegistryRow } from "@/app/registry-types";
import { sheetPath } from "@/api/hooks/printing";

const asRow = (a: RegistryRow): { id: string; stage: string } =>
  a as unknown as { id: string; stage: string };

const SHEET_STAGES = ["interview", "documents", "offer", "hired"];

/** Opens the print route in a new tab at once and closes itself: the print page does the rest. */
function OpenSheet({
  company,
  applicationId,
  onClose,
}: {
  company: string;
  applicationId: string;
  onClose(): void;
}) {
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current) return;
    opened.current = true;
    window.open(sheetPath(company, applicationId), "_blank", "noopener");
    onClose();
  }, [company, applicationId, onClose]);
  return null;
}

/** "Print sheet" in the applicant drawer: an A4 interview sheet for candidates called for interview. */
export const applicantActions: ApplicantAction[] = [
  {
    id: "print-sheet",
    label: "Print sheet",
    order: 60,
    permission: "applications.print",
    eligible: (a) =>
      SHEET_STAGES.includes(asRow(a).stage)
        ? true
        : "Only candidates called for interview have a sheet",
    Single: ({ company, application, onClose }) => (
      <OpenSheet company={company} applicationId={asRow(application).id} onClose={onClose} />
    ),
  },
];
