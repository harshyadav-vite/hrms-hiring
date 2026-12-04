import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { normalizeError } from "@/api/errors";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { useReturnRequest, type RequestItem } from "@/api/hooks/documents";
import { usePermission } from "@/shared/auth";
import { SelectField, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { SentHistoryIcon, useRepeatSendCheck } from "@/shared/components/sent-history";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { splitAddresses } from "@/modules/pipeline/schemas";
import { sendSchema, type SendFormValues } from "./schemas";

interface Props {
  company: string;
  applicationId: string;
  requestId: string;
  /** The items marked "Needs re-upload": the email lists each with its reason. */
  items: RequestItem[];
  onDone(): void;
  onClose(): void;
}

/**
 * "Send back": one email lists every item that needs a re-upload, with the reason of each. Same
 * sender and CC/BCC rules as every send (J06) and the 24-hour repeat warning (J09).
 */
export function SendBackDialog({
  company,
  applicationId,
  requestId,
  items,
  onDone,
  onClose,
}: Props) {
  const titleId = useId();
  const canHistory = usePermission("messages.history.view");
  const senders = useSenders(company);
  const send = useReturnRequest(company);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<SendFormValues>({
    resolver: zodResolver(sendSchema),
    defaultValues: { senderId: "", cc: "", bcc: "" },
  });
  const defaultSender = senders.data?.find((s) => s.isDefault)?.id ?? senders.data?.[0]?.id ?? "";
  useEffect(() => {
    if (defaultSender && !form.getValues("senderId")) form.setValue("senderId", defaultSender);
  }, [defaultSender, form]);
  const repeat = useRepeatSendCheck(company, [applicationId], "documents_reupload");

  const submit = form.handleSubmit(
    async (values) => {
      setFormError(null);
      try {
        await send.mutateAsync({
          requestId,
          senderId: values.senderId || null,
          cc: splitAddresses(values.cc),
          bcc: splitAddresses(values.bcc),
        });
        toast.success("Sent back to the candidate");
        onDone();
      } catch (e) {
        const error = normalizeError(e);
        setFormError(error.detail || error.title);
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void submit())}
    >
      <DialogTitle id={titleId}>Send back to the candidate</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? <Alert severity="error">{formError}</Alert> : null}
            <p className="m-0 text-sm text-ink-2">
              One email will ask the candidate to upload these again:
            </p>
            <ul className="m-0 flex list-none flex-col gap-1 p-0" aria-label="Items to fix">
              {items.map((item) => (
                <li key={item.itemId} className="text-sm">
                  <strong>{item.label}</strong>
                  <span className="text-ink-2"> — {item.reason}</span>
                </li>
              ))}
            </ul>
            <div className="flex items-center gap-1">
              <span className="text-sm text-ink-2">Email to the candidate</span>
              <SentHistoryIcon
                company={company}
                applicationId={applicationId}
                emailType="documents_reupload"
                canView={canHistory}
              />
            </div>
            {repeat.recentIds.length > 0 ? (
              <Alert severity="warning">
                A send-back email was already sent to this candidate in the last 24 hours. You can
                still send it.
              </Alert>
            ) : null}
            <SelectField<SendFormValues>
              name="senderId"
              label="Send from"
              options={(senders.data ?? []).map((s) => ({ value: s.id, label: senderLabel(s) }))}
              placeholder="Company default"
            />
            <TextField<SendFormValues>
              name="cc"
              label="CC"
              hint="Company email addresses only, separated by commas."
              autoComplete="off"
            />
            <TextField<SendFormValues>
              name="bcc"
              label="BCC"
              hint="Company email addresses only."
              autoComplete="off"
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={send.isPending}>
              {send.isPending ? "Sending…" : "Send back"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
