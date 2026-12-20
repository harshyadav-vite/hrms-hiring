import { Alert, Button } from "@mui/material";
import { useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import type { ApplicationDetail } from "@/api/hooks/applications";
import { downloadCompanyDocument } from "@/api/hooks/documents";
import {
  hiringRecordPath,
  useOfferLetters,
  useWithdrawLetter,
  type LetterState,
  type OfferLetterRow,
} from "@/api/hooks/offers";
import { usePermission } from "@/shared/auth";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { LoadingScreen } from "@/shared/components/feedback";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { DocumentViewer, companyDocumentSource, publicSource } from "@/shared/components/viewer";
import { formatDate, formatDateTime } from "@/shared/utils/format";
import { useReasonLabels } from "@/shared/hooks/useReasonLabels";
import { ReleaseDialog } from "./ReleaseDialog";

export const LETTER_CHIP: Record<LetterState, { label: string; tone: Tone }> = {
  released: { label: "Released, awaiting answer", tone: "info" },
  accepted: { label: "Accepted", tone: "success" },
  declined: { label: "Declined", tone: "danger" },
  withdrawn: { label: "Withdrawn", tone: "warning" },
  superseded: { label: "Replaced by a revision", tone: "neutral" },
};

interface Props {
  company: string;
  application: ApplicationDetail;
}

type Opened = { kind: "letter"; letter: OfferLetterRow } | { kind: "record" } | null;

/**
 * The applicant card's Offer tab: every letter of the application, newest first (released, revised,
 * withdrawn, answered), with the viewer beside it. Revise and withdraw need `offers.release`; the
 * hiring record button is for the HR admin only (`hiring_record.view`) and is the only place the
 * negotiated salary is ever shown in a document. Past accept-by a released letter carries an Overdue
 * chip: only a flag, nothing happens by itself (I05). There is no salary in any letter.
 */
export function OfferTab({ company, application }: Props) {
  const letters = useOfferLetters(company, application.id);
  const canRelease = usePermission("offers.release");
  const canHistory = usePermission("messages.history.view");
  const confirm = useConfirm();
  const withdrawReasons = useReasonLabels(company, "offer_withdraw");
  const withdraw = useWithdrawLetter(company);
  const [dialog, setDialog] = useState<"release" | OfferLetterRow | null>(null);
  const [opened, setOpened] = useState<Opened>(null);

  if (letters.isPending) return <LoadingScreen label="Loading the offer…" />;
  if (letters.isError) {
    return (
      <Alert
        severity="error"
        action={
          <Button color="inherit" size="small" onClick={() => void letters.refetch()}>
            Try again
          </Button>
        }
      >
        {normalizeError(letters.error).detail || "We could not load the offer."}
      </Alert>
    );
  }
  const data = letters.data;
  const shown: Opened =
    opened ?? (data.letters[0] ? { kind: "letter", letter: data.letters[0] } : null);

  const onWithdraw = async (letter: OfferLetterRow) => {
    const answer = await confirm({
      title: `Withdraw offer ${letter.referenceNo}`,
      body: (
        <>
          The offer to <strong>{application.candidateName}</strong> is taken back and the candidate
          returns to Documents with every document still verified. You can then release a new letter
          or reject the candidate. The candidate is not emailed.
        </>
      ),
      confirmLabel: "Withdraw offer",
      tone: "danger",
      reason: {
        label: "Reason (kept for the team)",
        required: true,
        minLength: 1,
        options: withdrawReasons,
      },
    });
    if (!answer) return;
    try {
      await withdraw.mutateAsync({
        letterId: letter.id,
        reason: (answer.reason ?? "").trim(),
      });
      toast.success("Offer withdrawn");
    } catch (e) {
      toastApiError(e, "We could not withdraw the offer.");
    }
  };

  const record = data.hiringRecord;
  return (
    <div className="flex flex-col gap-4">
      {data.release.eligible && data.mode === "release" && canRelease ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="contained" onClick={() => setDialog("release")}>
            Release offer letter
          </Button>
          <SentHistoryIcon
            company={company}
            applicationId={application.id}
            emailType="offer_letter"
            canView={canHistory}
          />
          {data.template?.isDraftSeed ? (
            <span className="text-sm text-ink-2">
              The job uses the DRAFT placeholder letter: choose the company&apos;s own template
              first.
            </span>
          ) : null}
        </div>
      ) : data.canRelease && data.release.reason && data.letters.length === 0 ? (
        <p className="m-0 text-sm text-ink-3">{data.release.reason}</p>
      ) : null}
      {record ? (
        <div className="flex flex-wrap items-center gap-2">
          {record.available ? (
            <Button variant="outlined" onClick={() => setOpened({ kind: "record" })}>
              Hiring record
            </Button>
          ) : application.stage === "hired" ? (
            <span className="text-sm text-ink-3">The hiring record is being made.</span>
          ) : null}
        </div>
      ) : null}
      {data.letters.length === 0 ? (
        <p className="m-0 text-sm text-ink-2">No offer letter has been released yet.</p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <ul className="m-0 flex list-none flex-col gap-3 p-0" aria-label="Offer letters">
            {data.letters.map((letter) => {
              const chip = LETTER_CHIP[letter.state];
              return (
                <li
                  key={letter.id}
                  className="flex flex-col gap-2 rounded border border-line p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <strong>{letter.referenceNo}</strong>
                    <ToneChip tone={chip.tone} label={chip.label} />
                    {letter.overdue ? <ToneChip tone="danger" label="Overdue" /> : null}
                  </div>
                  <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1">
                    <dt className="text-ink-3">Designation</dt>
                    <dd className="m-0">{letter.designation}</dd>
                    <dt className="text-ink-3">Joining date</dt>
                    <dd className="m-0">{formatDate(letter.joiningDate)}</dd>
                    <dt className="text-ink-3">Accept by</dt>
                    <dd className="m-0">{formatDate(letter.acceptBy)}</dd>
                    <dt className="text-ink-3">Released</dt>
                    <dd className="m-0">
                      {formatDateTime(letter.releasedAt)}
                      {letter.releasedByName ? ` by ${letter.releasedByName}` : ""}
                    </dd>
                    {letter.respondedAt ? (
                      <>
                        <dt className="text-ink-3">Answered</dt>
                        <dd className="m-0">
                          {formatDateTime(letter.respondedAt)}
                          {letter.acceptedName ? ` by ${letter.acceptedName}` : ""}
                        </dd>
                      </>
                    ) : null}
                    {letter.responseReason ? (
                      <>
                        <dt className="text-ink-3">Candidate&apos;s reason</dt>
                        <dd className="m-0">{letter.responseReason}</dd>
                      </>
                    ) : null}
                    {letter.reviseReason ? (
                      <>
                        <dt className="text-ink-3">Revised because</dt>
                        <dd className="m-0">{letter.reviseReason}</dd>
                      </>
                    ) : null}
                    {letter.withdrawReason ? (
                      <>
                        <dt className="text-ink-3">Withdrawn because</dt>
                        <dd className="m-0">{letter.withdrawReason}</dd>
                      </>
                    ) : null}
                  </dl>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={() => setOpened({ kind: "letter", letter })}
                    >
                      View letter
                    </Button>
                    {canRelease && letter.state === "released" ? (
                      <>
                        <Button size="small" variant="outlined" onClick={() => setDialog(letter)}>
                          Revise
                        </Button>
                        <Button
                          size="small"
                          variant="outlined"
                          color="error"
                          onClick={() => void onWithdraw(letter)}
                        >
                          Withdraw
                        </Button>
                      </>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
          <div className="min-h-[420px]">
            {shown?.kind === "record" && record?.available && record.documentId ? (
              <DocumentViewer
                source={publicSource(hiringRecordPath(company, application.id))}
                title={`Hiring record of ${application.candidateName}`}
                download={() => downloadCompanyDocument(company, record.documentId as string)}
              />
            ) : shown?.kind === "letter" ? (
              <DocumentViewer
                key={shown.letter.id}
                source={companyDocumentSource(company, shown.letter.documentId)}
                title={`Offer letter ${shown.letter.referenceNo}`}
                download={() => downloadCompanyDocument(company, shown.letter.documentId)}
              />
            ) : null}
          </div>
        </div>
      )}
      {dialog ? (
        <ReleaseDialog
          company={company}
          application={application}
          {...(dialog === "release" ? {} : { revising: dialog })}
          onDone={() => setDialog(null)}
          onClose={() => setDialog(null)}
        />
      ) : null}
    </div>
  );
}
