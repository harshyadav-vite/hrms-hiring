import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useState } from "react";
import { FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import type { ApplicationRow } from "@/api/hooks/applications";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { useSignatoryOptions } from "@/api/hooks/masterLists";
import {
  usePreviewLetter,
  useReleaseLetter,
  useReviseLetter,
  type LetterPreview,
  type OfferLetterRow,
} from "@/api/hooks/offers";
import { usePermission } from "@/shared/auth";
import { useConfirm } from "@/shared/components/confirm";
import {
  DateField,
  ReasonPickerField,
  SelectField,
  TextField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { SentHistoryIcon, useRepeatSendCheck } from "@/shared/components/sent-history";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";
import { useReasonLabels } from "@/shared/hooks/useReasonLabels";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatDate } from "@/shared/utils/format";
import { REASON_MAX, defaultAcceptBy, releaseSchema, type ReleaseFormValues } from "./schemas";

interface Props {
  company: string;
  application: Pick<ApplicationRow, "id" | "candidateName" | "jobTitle">;
  /** Set when revising a released letter. */
  revising?: OfferLetterRow;
  onDone(): void;
  onClose(): void;
}

const signatoryKey = (company: string) => `hrms.offer.signatory.${company}`;

function storedSignatory(company: string): string {
  try {
    return window.localStorage.getItem(signatoryKey(company)) ?? "";
  } catch {
    return "";
  }
}

function rememberSignatory(company: string, id: string) {
  try {
    if (id) window.localStorage.setItem(signatoryKey(company), id);
    else window.localStorage.removeItem(signatoryKey(company));
  } catch {
    /* storage is only a convenience */
  }
}

export const PREPARING_MESSAGE = "Preparing the letter. This can take up to a minute or two.";

function SalaryLines({ lines }: { lines: string[] }) {
  return (
    <ul className="m-0 mt-1 list-disc pl-5">
      {lines.map((line, i) => (
        <li key={i}>{line}</li>
      ))}
    </ul>
  );
}

/**
 * Release (or revise) the offer letter, preview first: fill in the designation, the joining and
 * accept-by dates and the sender, press Preview to read the filled PDF, then Release. The letter is
 * made again with its reference number at release and is the same in every other way (AS-20), so
 * changing any input after a preview asks for a new preview. Release is a deliberate step that names
 * the candidate. Pay wording in the inputs is refused with the matching lines (I04); the letter has
 * no salary field. More offers than openings asks for confirmation first (I08).
 */
export function ReleaseDialog({ company, application, revising, onDone, onClose }: Props) {
  const titleId = useId();
  const confirm = useConfirm();
  const canHistory = usePermission("messages.history.view");
  const senders = useSenders(company);
  const signatories = useSignatoryOptions(company);
  const preview = usePreviewLetter(company, application.id);
  const release = useReleaseLetter(company, application.id);
  const revise = useReviseLetter(company);
  const reviseReasons = useReasonLabels(company, "offer_revise");
  const [made, setMade] = useState<LetterPreview | null>(null);
  const [madeFor, setMadeFor] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const repeat = useRepeatSendCheck(company, [application.id], "offer_letter");

  const form = useForm<ReleaseFormValues>({
    resolver: zodResolver(releaseSchema(Boolean(revising))),
    defaultValues: {
      designation: revising?.designation ?? application.jobTitle,
      joiningDate: revising?.joiningDate ?? "",
      acceptBy: revising?.acceptBy ?? defaultAcceptBy(),
      senderId: "",
      signatoryId: "",
      reason: "",
    },
  });
  const defaultSender = senders.data?.find((s) => s.isDefault)?.id ?? senders.data?.[0]?.id ?? "";
  useEffect(() => {
    if (defaultSender && !form.getValues("senderId")) form.setValue("senderId", defaultSender);
  }, [defaultSender, form]);

  // "Signed by" remembers the last choice per company, but only while that person is still active.
  const signatoryList = signatories.data;
  useEffect(() => {
    if (!signatoryList || form.getValues("signatoryId")) return;
    const last = storedSignatory(company);
    if (last && signatoryList.some((s) => s.id === last)) form.setValue("signatoryId", last);
  }, [signatoryList, company, form]);

  // The preview describes exactly these inputs: any change makes it stale.
  const watched = useWatch({
    control: form.control,
    name: ["designation", "joiningDate", "acceptBy", "senderId", "signatoryId"],
  });
  const reasonText = useWatch({ control: form.control, name: "reason" });
  const signature = JSON.stringify(watched);
  const stale = made !== null && madeFor !== signature;

  const fail = (e: unknown) => {
    const error = normalizeError(e);
    if (error.code === "TIMEOUT") {
      // Only after the long wait: the server may still be finishing, so do not blame the network.
      setFormError(
        "The letter is taking longer than expected. Wait a minute, then press Preview again. A letter already released will not be sent twice.",
      );
      return;
    }
    setLines(error.code === "SALARY_WORDS_FOUND" ? (error.fieldErrors.lines ?? []) : []);
    if (error.code === "PREVIEW_STALE") setMade(null);
    const placed = error.code === "VALIDATION_ERROR" && applyFieldErrors(e, form.setError);
    if (!placed) setFormError(error.detail || error.title);
  };

  const runPreview = form.handleSubmit(
    async (values) => {
      setFormError(null);
      setLines([]);
      try {
        const result = await preview.mutateAsync({
          designation: values.designation.trim(),
          joiningDate: values.joiningDate,
          acceptBy: values.acceptBy,
          senderId: values.senderId || null,
          signatoryId: values.signatoryId || null,
        });
        rememberSignatory(company, values.signatoryId);
        setMade(result);
        setMadeFor(signature);
      } catch (e) {
        setMade(null);
        fail(e);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const draft = made?.warnings.includes("DRAFT_TEMPLATE") ?? false;
  const overOpenings = made?.warnings.includes("OPENINGS_EXCEEDED") ?? false;
  const pending = release.isPending || revise.isPending;
  const busy = preview.isPending || pending;
  const reasonOk = !revising || reasonText.trim().length > 0;

  const doRelease = async () => {
    if (!made || stale) return;
    if (overOpenings) {
      const sure = await confirm({
        title: "More offers than openings",
        body: "This job already has as many released or accepted offers as it has openings. You can still release this letter.",
        confirmLabel: "Release anyway",
      });
      if (!sure) return;
    }
    const ok = await confirm({
      title: revising ? "Release the revised letter" : "Release the offer letter",
      body: (
        <>
          The offer letter is emailed to <strong>{application.candidateName}</strong> now, with the
          status page link. {revising ? "The earlier letter is replaced. " : ""}A released letter
          cannot be edited; changing it later means a revised letter.
        </>
      ),
      confirmLabel: "Release letter",
    });
    if (!ok) return;
    setFormError(null);
    try {
      if (revising) {
        await revise.mutateAsync({
          letterId: revising.id,
          previewId: made.previewId,
          reason: reasonText.trim(),
        });
        toast.success("Revised offer letter sent");
      } else {
        await release.mutateAsync({ previewId: made.previewId });
        toast.success(`Offer letter sent to ${application.candidateName}`);
      }
      onDone();
    } catch (e) {
      fail(e);
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth={made ? "lg" : "sm"}
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void runPreview())}
    >
      <DialogTitle id={titleId}>
        {revising ? "Revise offer letter" : "Release offer letter"}
      </DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void runPreview(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            <p className="m-0 text-sm text-ink-2">
              {application.candidateName} · {application.jobTitle}
              {revising ? ` · replaces ${revising.referenceNo}` : ""}
            </p>
            {busy ? (
              <Alert severity="info" role="status">
                {PREPARING_MESSAGE}
              </Alert>
            ) : null}
            {formError ? (
              <Alert severity="error">
                {formError}
                {lines.length > 0 ? <SalaryLines lines={lines} /> : null}
              </Alert>
            ) : null}
            <div className={made ? "grid gap-4 lg:grid-cols-2" : "flex flex-col gap-3"}>
              <div className="flex flex-col gap-3">
                <TextField<ReleaseFormValues>
                  name="designation"
                  label="Designation"
                  required
                  maxLength={200}
                  hint="Shown in the letter. Do not put pay in it."
                />
                <DateField<ReleaseFormValues> name="joiningDate" label="Joining date" required />
                <DateField<ReleaseFormValues>
                  name="acceptBy"
                  label="Accept by"
                  required
                  hint="The candidate can still answer after this date; staff see an Overdue flag."
                />
                <SelectField<ReleaseFormValues>
                  name="senderId"
                  label="Send from"
                  options={(senders.data ?? []).map((s) => ({
                    value: s.id,
                    label: senderLabel(s),
                  }))}
                  placeholder="Company default"
                />
                {signatoryList && signatoryList.length > 0 ? (
                  <SelectField<ReleaseFormValues>
                    name="signatoryId"
                    label="Signed by"
                    options={signatoryList.map((s) => ({
                      value: s.id,
                      label: `${s.name}, ${s.title}`,
                    }))}
                    placeholder="Default (sender name)"
                    hint="Printed under the signature. The name and title are copied into this letter."
                  />
                ) : null}
                {revising ? (
                  <ReasonPickerField<ReleaseFormValues>
                    name="reason"
                    label="Why is the letter revised?"
                    required
                    options={reviseReasons}
                    rows={2}
                    maxLength={REASON_MAX}
                  />
                ) : null}
                <div className="flex items-center gap-1">
                  <span className="text-sm text-ink-2">Email to the candidate</span>
                  <SentHistoryIcon
                    company={company}
                    applicationId={application.id}
                    emailType="offer_letter"
                    canView={canHistory}
                  />
                </div>
                {repeat.recentIds.length > 0 ? (
                  <Alert severity="warning">
                    An offer letter email was already sent to this candidate in the last 24 hours.
                    You can still send it.
                  </Alert>
                ) : null}
                {made && !stale ? (
                  <>
                    {draft ? (
                      <Alert severity="warning">
                        This job still uses the draft placeholder letter. Upload the company&apos;s
                        own template and choose it in the job&apos;s Offer tab before releasing.
                      </Alert>
                    ) : null}
                    {overOpenings ? (
                      <Alert severity="warning">
                        This job already has as many offers out or accepted as it has openings.
                      </Alert>
                    ) : null}
                    <p className="m-0 text-xs text-ink-3">
                      Preview made on {formatDate(made.offerDate)} from {made.templateName} version{" "}
                      {made.templateVersion}. The reference number is assigned when you release.
                    </p>
                  </>
                ) : null}
                {stale ? (
                  <Alert severity="info">
                    You changed the details after the preview. Preview the letter again.
                  </Alert>
                ) : null}
              </div>
              {made ? (
                <div className="min-h-[420px]" aria-label="Letter preview">
                  <DocumentViewer
                    source={companyDocumentSource(company, made.documentId)}
                    title={`Offer letter preview for ${application.candidateName}`}
                  />
                </div>
              ) : null}
            </div>
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="outlined" disabled={preview.isPending || pending}>
              {preview.isPending ? "Making the preview…" : made ? "Preview again" : "Preview"}
            </Button>
            <Button
              variant="contained"
              onClick={() => void doRelease()}
              disabled={!made || stale || draft || pending || !reasonOk}
            >
              {pending ? "Releasing…" : revising ? "Release revised letter" : "Release letter"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
