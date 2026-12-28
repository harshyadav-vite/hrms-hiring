import { Alert } from "@mui/material";
import { useEffect } from "react";
import { useFormContext } from "react-hook-form";
import { senderLabel, useSenders } from "@/api/hooks/companies";
import { SelectField, TextField } from "@/shared/components/fields";
import { useRepeatSendCheck, type EmailType } from "@/shared/components/sent-history";

export interface MailValues {
  senderId: string;
  cc: string;
  bcc: string;
}

/** "Send from", CC and BCC (company addresses only, J06) and the J09 repeat-send warning. */
export function MailFields({
  company,
  applicationIds,
  emailType,
  what,
}: {
  company: string;
  applicationIds: string[];
  emailType: EmailType;
  /** For the warning: "an interview invitation". */
  what: string;
}) {
  const form = useFormContext<MailValues>();
  const senders = useSenders(company);
  const repeat = useRepeatSendCheck(company, applicationIds, emailType);
  const defaultSender = senders.data?.find((s) => s.isDefault)?.id ?? senders.data?.[0]?.id ?? "";
  useEffect(() => {
    if (defaultSender && !form.getValues("senderId")) form.setValue("senderId", defaultSender);
  }, [defaultSender, form]);
  const n = repeat.recentIds.length;
  return (
    <div className="flex flex-col gap-3 rounded border border-line p-3">
      {n > 0 ? (
        <Alert severity="warning">
          {applicationIds.length === 1
            ? `${cap(what)} was already sent to this candidate in the last 24 hours.`
            : `${n} of these candidates were already sent ${what} in the last 24 hours.`}{" "}
          You can still send it.
        </Alert>
      ) : null}
      <SelectField<MailValues>
        name="senderId"
        label="Send from"
        placeholder="Company default"
        options={(senders.data ?? []).map((s) => ({ value: s.id, label: senderLabel(s) }))}
      />
      <TextField<MailValues>
        name="cc"
        label="CC"
        autoComplete="off"
        hint="Company email addresses only, separated by commas."
      />
      <TextField<MailValues>
        name="bcc"
        label="BCC"
        autoComplete="off"
        hint="Company email addresses only."
      />
    </div>
  );
}

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
