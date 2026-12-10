import { Dialog, DialogContent, DialogTitle } from "@mui/material";
import { useId, useMemo, useRef } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { fetchResumesPdf } from "@/api/hooks/printing";
import { IconAction } from "@/shared/components/feedback";
import { DocumentViewer, type ViewerSource } from "@/shared/components/viewer";

/** Print bytes the viewer already holds, through a hidden frame (nothing is fetched again). */
function printPdf(data: ArrayBuffer): void {
  const url = URL.createObjectURL(new Blob([data], { type: "application/pdf" }));
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  // No `sandbox` here: browsers refuse to load their PDF viewer inside a sandboxed frame, so the
  // frame stays empty and print() throws (BUG-U33-05). The bytes are safe to show as they are:
  // core.pdf merge_pdfs strips every page's /Annots and /AA and copies no document-level actions,
  // and the browser's PDF viewer does not run page scripts.
  frame.style.cssText = "position:fixed;width:0;height:0;border:0;visibility:hidden";
  frame.onload = () => {
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    window.setTimeout(() => {
      URL.revokeObjectURL(url);
      frame.remove();
    }, 60_000);
  };
  frame.src = url;
  document.body.appendChild(frame);
}

/**
 * The day's resumes merged in slot order, in the shared viewer. The server stamps "Printed by …
 * · Confidential" on every page and logs the print when it builds the file, so Print here only
 * sends the bytes already loaded to the printer.
 */
export function ResumesDialog({
  company,
  batchId,
  onClose,
}: {
  company: string;
  batchId: string;
  onClose(): void;
}) {
  const titleId = useId();
  const loaded = useRef<ArrayBuffer | null>(null);
  const source = useMemo<ViewerSource>(
    () => ({
      load: async () => {
        const pdf = await fetchResumesPdf(company, batchId);
        loaded.current = pdf.data;
        if (pdf.skipped > 0) {
          const who = pdf.skippedNumbers.length > 0 ? ` (${pdf.skippedNumbers.join(", ")})` : "";
          toast.warning(
            `${pdf.skipped} ${pdf.skipped === 1 ? "resume is" : "resumes are"} left out${who}: no PDF, or the file is protected, damaged or too large. Open ${pdf.skipped === 1 ? "it" : "them"} from the candidate instead.`,
          );
        }
        return pdf;
      },
    }),
    [company, batchId],
  );
  const onPrint = () => {
    try {
      if (loaded.current) printPdf(loaded.current);
      else toast.error("The resumes are not loaded yet.");
    } catch (e) {
      toastApiError(e, "Could not print the resumes");
    }
  };
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="lg" aria-labelledby={titleId}>
      <div className="flex items-center justify-between pr-2">
        <DialogTitle id={titleId}>Resumes for the day</DialogTitle>
        <IconAction icon="X" label="Close" onClick={onClose} />
      </div>
      <DialogContent dividers sx={{ p: 0, height: "75vh" }}>
        <DocumentViewer
          source={source}
          title="Resumes in slot order"
          allowPrint
          onPrint={onPrint}
        />
      </DialogContent>
    </Dialog>
  );
}
