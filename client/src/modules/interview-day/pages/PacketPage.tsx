import { Button } from "@mui/material";
import { Link, useParams } from "react-router";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import { usePacket } from "@/api/hooks/interviews";
import { useCompany } from "@/shared/auth";
import { LoadingScreen, MessageScreen } from "@/shared/components/feedback";
import { PageHeader } from "@/shared/components/PageHeader";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";
import { DecisionForm } from "../components/DecisionForm";
import { DecisionHistory } from "../components/DecisionHistory";
import { PacketAnswers } from "../components/PacketAnswers";
import { PacketSummary } from "../components/PacketSummary";
import { TestScoreCard } from "../components/PacketTestCard";

/**
 * The interview packet (H13): summary and test score on top, the answers on the left and the resume
 * in the viewer on the right. Tablet and desktop show the two panes side by side; a phone stacks
 * them. The decision form sits on the same screen.
 */
export default function PacketPage() {
  const { slug: company } = useCompany();
  const { id = "" } = useParams();
  const packet = usePacket(company, id);

  if (packet.isLoading) return <LoadingScreen label="Opening the interview packet…" />;
  if (packet.isError || !packet.data) {
    return (
      <MessageScreen title="This interview packet could not be opened">
        It may not exist, or it may belong to a job you do not sit on.
      </MessageScreen>
    );
  }
  const data = packet.data;
  const resume = data.resume;
  const day = data.interview?.batchId;
  return (
    <div className="flex flex-col">
      <PageHeader
        title="Interview packet"
        subtitle={`${data.summary.candidateName} · ${data.summary.jobTitle}`}
        breadcrumbs={[
          { label: "Interviews", to: `/c/${company}/interviews` },
          ...(day ? [{ label: "Interview day", to: `/c/${company}/interviews/day/${day}` }] : []),
          { label: "Packet" },
        ]}
        actions={
          data.can.print ? (
            <Button
              component={Link}
              to={`/print/applications/${data.applicationId}/sheet`}
              target="_blank"
              variant="outlined"
            >
              Print sheet
            </Button>
          ) : undefined
        }
      />
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-3">
          <PacketSummary packet={data} company={company} />
          <TestScoreCard packet={data} company={company} />
          <section
            aria-label="Panel decision"
            className="flex flex-col gap-3 rounded border border-line bg-surface p-3"
          >
            <DecisionForm company={company} packet={data} />
            <h2 className="m-0 text-sm font-semibold">Decision history</h2>
            <DecisionHistory decisions={data.decisions} scoreMax={data.scoreMax} />
          </section>
          <section aria-label="Answers" className="rounded border border-line bg-surface p-3">
            <h2 className="m-0 mb-2 text-sm font-semibold">Answers</h2>
            <PacketAnswers
              company={company}
              applicationId={data.applicationId}
              number={data.summary.number}
              answers={data.form}
            />
          </section>
        </div>
        <section
          aria-label="Resume"
          className="min-w-0 rounded border border-line bg-surface p-3 md:sticky md:top-2 md:self-start"
        >
          <h2 className="m-0 mb-2 text-sm font-semibold">Resume</h2>
          {resume ? (
            <div className="h-[70vh] min-h-[420px]">
              <DocumentViewer
                source={companyDocumentSource(company, resume.documentId)}
                title={resume.filename || "Resume"}
                download={() => downloadCompanyDocument(company, resume.documentId)}
              />
            </div>
          ) : (
            <p className="m-0 text-sm text-ink-3">No resume was uploaded with this application.</p>
          )}
        </section>
      </div>
    </div>
  );
}
