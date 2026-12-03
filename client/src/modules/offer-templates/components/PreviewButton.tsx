import { Button } from "@mui/material";
import { useState } from "react";
import { toastApiError } from "@/api/errors";
import { usePreviewOfferTemplate } from "@/api/hooks/offers";
import { Icon } from "@/shared/components/feedback";
import { DocumentDialog } from "@/modules/job-test-set/DocumentDialog";

export interface PreviewButtonProps {
  company: string;
  templateId: string;
  templateName: string;
  disabled?: boolean;
}

/**
 * Makes a sample letter (fake candidate, real merge fields) as a PDF and opens it in the viewer.
 * The server converts it with LibreOffice, which can take a little while.
 */
export function PreviewButton({ company, templateId, templateName, disabled }: PreviewButtonProps) {
  const preview = usePreviewOfferTemplate(company);
  const [documentId, setDocumentId] = useState<string | null>(null);

  const run = async () => {
    try {
      const result = await preview.mutateAsync(templateId);
      setDocumentId(result.documentId);
    } catch (e) {
      toastApiError(e, "The preview could not be made");
    }
  };

  return (
    <>
      <Button
        variant="outlined"
        startIcon={<Icon name="Eye" size={15} decorative />}
        disabled={disabled || preview.isPending}
        onClick={() => void run()}
      >
        {preview.isPending ? "Making the preview…" : "Preview with sample data"}
      </Button>
      {preview.isPending ? (
        <span role="status" className="sr-only">
          Making the preview, this can take up to a minute
        </span>
      ) : null}
      {documentId ? (
        <DocumentDialog
          company={company}
          documentId={documentId}
          title={`Preview: ${templateName}`}
          onClose={() => setDocumentId(null)}
        />
      ) : null}
    </>
  );
}
