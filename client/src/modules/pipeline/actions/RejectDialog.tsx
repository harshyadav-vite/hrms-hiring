import { zodResolver } from "@hookform/resolvers/zod";
import {
  Alert,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
} from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { Controller, FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { normalizeError, toastApiError, useIdempotentMutation } from "@/api/errors";
import {
  bulkReject,
  useRejectApplication,
  type ApplicationRow,
  type RejectInput,
} from "@/api/hooks/applications";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { useMasterOptions } from "@/api/hooks/masters";
import { selectionBody, type BulkResult, type Selection } from "@/shared/components/bulk";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { SentHistoryIcon, useRepeatSendCheck } from "@/shared/components/sent-history";
import { usePermission } from "@/shared/auth";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { rejectSchema, splitAddresses, type RejectFormValues } from "../schemas";

interface Props {
  company: string;
  rows: ApplicationRow[];
  /** One row: the single reject. Several or a selection: the bulk reject (one reason for all). */
  selection?: Selection;
  onDone(result?: BulkResult): void;
  onClose(): void;
}

function toInput(v: RejectFormValues): RejectInput {
  return {
    rejectionReasonId: v.rejectionReasonId,
    comment: v.comment.trim(),
    sendEmail: v.sendEmail,
    ...(v.sendEmail
      ? {
          senderId: v.senderId || null,
          cc: splitAddresses(v.cc),
          bcc: splitAddresses(v.bcc),
        }
      : {}),
  };
}

/**
 * Reject with a reason from the master list and an optional rejection email from a company sender
 * (CC/BCC to company addresses only, J06). Shows the J09 warning when the same email went out in the
 * last 24 hours. Used for one application and for the bulk bar.
 */
export function RejectDialog({ company, rows, selection, onDone, onClose }: Props) {
  const titleId = useId();
  const bulk = Boolean(selection);
  const canHistory = usePermission("messages.history.view");
  const reasons = useMasterOptions(company, "rejection-reasons");
  const senders = useSenders(company);
  const [formError, setFormError] = useState<string | null>(null);
  const single = useRejectApplication(company);
  const many = useIdempotentMutation<RejectInput, BulkResult>({
    mutationFn: (input, ctx) =>
      bulkReject(company, selectionBody(selection as Selection), input, ctx.idempotencyKey),
  });

  const form = useForm<RejectFormValues>({
    resolver: zodResolver(rejectSchema),
    defaultValues: {
      rejectionReasonId: "",
      comment: "",
      sendEmail: false,
      senderId: "",
      cc: "",
      bcc: "",
    },
  });
  const sendEmail = form.watch("sendEmail");
  const ids = useMemo(() => rows.map((r) => r.id), [rows]);
  const repeat = useRepeatSendCheck(company, sendEmail ? ids : [], "rejection");
  const defaultSender = senders.data?.find((s) => s.isDefault)?.id ?? senders.data?.[0]?.id ?? "";
  useEffect(() => {
    if (defaultSender && !form.getValues("senderId")) form.setValue("senderId", defaultSender);
  }, [defaultSender, form]);

  const count = selection ? (selection.mode === "ids" ? selection.ids.length : selection.count) : 1;
  const first = rows[0];

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      const input = toInput(values);
      try {
        if (selection) {
          onDone(await many.mutateAsync(input));
        } else if (first) {
          await single.mutateAsync({ id: first.id, ...input });
          toast.success(`Rejected ${first.number}`);
          onDone();
        }
      } catch (e) {
        const error = normalizeError(e);
        if (selection) toastApiError(e, "The bulk reject failed.");
        else setFormError(error.detail || error.title);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );
  const pending = single.isPending || many.isPending;

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
      slotProps={{ transition: { onEntered: () => form.setFocus("rejectionReasonId") } }}
    >
      <DialogTitle id={titleId}>
        {bulk ? `Reject ${count} applications` : `Reject ${first?.number ?? ""}`}
      </DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? <Alert severity="error">{formError}</Alert> : null}
            {!bulk && first ? (
              <p className="m-0 text-sm text-ink-2">
                {first.candidateName} · {first.jobTitle}
              </p>
            ) : null}
            <SelectField<RejectFormValues>
              name="rejectionReasonId"
              label="Reason"
              required
              placeholder="Choose a reason"
              options={(reasons.data ?? []).map((r) => ({ value: r.id, label: r.label }))}
              hint={bulk ? "One reason is recorded for every application." : undefined}
            />
            <TextField<RejectFormValues>
              name="comment"
              label="Comment (internal)"
              multiline
              rows={2}
              maxLength={500}
            />
            <div className="flex items-center gap-1">
              <Controller
                control={form.control}
                name="sendEmail"
                render={({ field }) => (
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={field.value}
                        onChange={(e) => field.onChange(e.target.checked)}
                      />
                    }
                    label="Send rejection email to the candidate"
                  />
                )}
              />
              <SentHistoryIcon
                company={company}
                {...(bulk ? { applicationIds: ids } : { applicationId: first?.id ?? "" })}
                emailType="rejection"
                canView={canHistory}
              />
            </div>
            {sendEmail ? (
              <div className="flex flex-col gap-3 rounded border border-line p-3">
                {repeat.recentIds.length > 0 ? (
                  <Alert severity="warning">
                    {repeat.recentIds.length === 1
                      ? "A rejection email was already sent to this candidate in the last 24 hours."
                      : `${repeat.recentIds.length} of these candidates were already sent a rejection email in the last 24 hours.`}{" "}
                    You can still send it.
                  </Alert>
                ) : null}
                <SelectField<RejectFormValues>
                  name="senderId"
                  label="Send from"
                  options={(senders.data ?? []).map((s) => ({
                    value: s.id,
                    label: senderLabel(s),
                  }))}
                  placeholder="Company default"
                />
                <TextField<RejectFormValues>
                  name="cc"
                  label="CC"
                  hint="Company email addresses only, separated by commas."
                  autoComplete="off"
                />
                <TextField<RejectFormValues>
                  name="bcc"
                  label="BCC"
                  hint="Company email addresses only."
                  autoComplete="off"
                />
              </div>
            ) : null}
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" color="error" disabled={pending}>
              {pending ? "Rejecting…" : bulk ? `Reject ${count}` : "Reject"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
