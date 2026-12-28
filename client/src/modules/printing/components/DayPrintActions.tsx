import { Button } from "@mui/material";
import { useState } from "react";
import { batchSheetsPath } from "@/api/hooks/printing";
import { usePermission } from "@/shared/auth";
import { Icon } from "@/shared/components/feedback";
import { ResumesDialog } from "./ResumesDialog";

/**
 * "Print day sheets" (every sheet of the day, one per page, slot order) and "Resumes PDF" (merged, in
 * the viewer) for an interview-day screen. Shown to holders of `applications.print`; the server
 * checks the key on the job and logs every print.
 */
export function DayPrintActions({ company, batchId }: { company: string; batchId: string }) {
  const canPrint = usePermission("applications.print");
  const [resumes, setResumes] = useState(false);
  if (!canPrint) return null;
  return (
    <div className="flex items-center gap-2">
      <Button
        variant="outlined"
        size="small"
        startIcon={<Icon name="Printer" size={14} decorative />}
        component="a"
        href={batchSheetsPath(company, batchId)}
        target="_blank"
        rel="noopener"
      >
        Print day sheets
      </Button>
      <Button
        variant="outlined"
        size="small"
        startIcon={<Icon name="FileText" size={14} decorative />}
        onClick={() => setResumes(true)}
      >
        Resumes PDF
      </Button>
      {resumes ? (
        <ResumesDialog company={company} batchId={batchId} onClose={() => setResumes(false)} />
      ) : null}
    </div>
  );
}
