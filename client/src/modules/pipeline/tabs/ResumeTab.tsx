import type { ApplicationDetail } from "@/api/hooks/applications";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";

/**
 * The resume the candidate uploaded, in the shared viewer. Download goes through the audited
 * endpoint (AS-44); the server decides who may open the file (application visibility).
 */
export function ResumeTab({
  company,
  application,
}: {
  company: string;
  application: ApplicationDetail;
}) {
  const resume = application.resume;
  if (!resume)
    return <p className="text-sm text-ink-3">No resume was uploaded with this application.</p>;
  return (
    <div className="h-[70vh] min-h-[420px]">
      <DocumentViewer
        source={companyDocumentSource(company, resume.documentId)}
        title={resume.filename || "Resume"}
        download={() => downloadCompanyDocument(company, resume.documentId)}
      />
    </div>
  );
}
