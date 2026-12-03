import { Dialog, DialogContent, DialogTitle } from "@mui/material";
import { useId, useMemo, useRef } from "react";
import { toast } from "sonner";
import {
  downloadCompanyDocument,
  fetchCompanyDocument,
  markDocumentPrinted,
} from "@/api/hooks/documents";
import { toastApiError } from "@/api/errors";
import { IconAction } from "@/shared/components/feedback";
import { DocumentViewer, type ViewerSource } from "@/shared/components/viewer";

export interface DocumentDialogProps {
  company: string;
  documentId: string;
  title: string;
  onClose(): void;
}

/** Print bytes the viewer already fetched, through a hidden frame (nothing is fetched again). */
function printPdf(data: ArrayBuffer): void {
  const url = URL.createObjectURL(new Blob([data], { type: "application/pdf" }));
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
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
 * A staff document in a dialog (zoom, thumbnails). Viewing, downloading and printing all go through
 * the audited endpoints: the server decides access and records `document.viewed`, `.downloaded`
 * and `.printed`. Print is logged first and only then sent to the printer.
 */
export function DocumentDialog({ company, documentId, title, onClose }: DocumentDialogProps) {
  const titleId = useId();
  const loaded = useRef<ArrayBuffer | null>(null);
  const source = useMemo<ViewerSource>(
    () => ({
      load: async () => {
        const doc = await fetchCompanyDocument(company, documentId);
        loaded.current = doc.data;
        return doc;
      },
    }),
    [company, documentId],
  );

  const onPrint = () => {
    void (async () => {
      try {
        await markDocumentPrinted(company, documentId);
        if (loaded.current) printPdf(loaded.current);
        else toast.error("The document is not loaded yet.");
      } catch (e) {
        toastApiError(e, "Could not print this document");
      }
    })();
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="lg" aria-labelledby={titleId}>
      <div className="flex items-center justify-between pr-2">
        <DialogTitle id={titleId}>{title}</DialogTitle>
        <IconAction icon="X" label="Close" onClick={onClose} />
      </div>
      <DialogContent dividers sx={{ p: 0, height: "75vh" }}>
        <DocumentViewer
          source={source}
          title={title}
          allowPrint
          onPrint={onPrint}
          download={async () => {
            try {
              await downloadCompanyDocument(company, documentId);
            } catch (e) {
              toastApiError(e, "Could not download this document");
            }
          }}
        />
      </DialogContent>
    </Dialog>
  );
}
