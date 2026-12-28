import { zodResolver } from "@hookform/resolvers/zod";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useId, useMemo, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import { useScheduleInterview } from "@/api/hooks/interviews";
import { useJob } from "@/api/hooks/jobs";
import type { ApplicationRow } from "@/api/hooks/applications";
import { usePermission } from "@/shared/auth";
import {
  DateField,
  SelectField,
  TextField,
  TimeField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatDateTime } from "@/shared/utils/format";
import { scheduleSchema, splitAddresses, type ScheduleFormValues } from "../schemas";
import { istToIso } from "../time";
import { MailFields } from "@/shared/components/mail";
import { PlaceFields } from "./PlaceFields";

interface Props {
  company: string;
  application: ApplicationRow;
  onDone(): void;
  onClose(): void;
}

/** Schedule one interview: round, date, start, length, place, a note, then the invitation email. */
export function ScheduleSingleDialog({ company, application, onDone, onClose }: Props) {
  const titleId = useId();
  const canHistory = usePermission("messages.history.view");
  const job = useJob(company, application.jobId);
  const schedule = useScheduleInterview(company);
  const [formError, setFormError] = useState<string | null>(null);
  const rounds = job.data?.rounds ?? [];

  const form = useForm<ScheduleFormValues>({
    resolver: zodResolver(scheduleSchema),
    defaultValues: {
      roundNo: "",
      date: "",
      time: "",
      durationMinutes: "30",
      mode: "in_person",
      venue: "",
      meetingUrl: "",
      candidateNote: "",
      senderId: "",
      cc: "",
      bcc: "",
    },
  });
  // One round: choose it for the user.
  const onlyRound = rounds.length === 1 ? String(rounds[0]?.no) : "";
  useEffect(() => {
    if (onlyRound && !form.getValues("roundNo")) form.setValue("roundNo", onlyRound);
  }, [onlyRound, form]);
  const ids = useMemo(() => [application.id], [application.id]);

  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        const row = await schedule.mutateAsync({
          applicationId: application.id,
          roundNo: Number(v.roundNo),
          startsAt: istToIso(v.date, v.time),
          durationMinutes: Number(v.durationMinutes),
          mode: v.mode,
          ...(v.mode === "in_person"
            ? { venue: v.venue.trim() }
            : { meetingUrl: v.meetingUrl.trim() }),
          candidateNote: v.candidateNote.trim(),
          senderId: v.senderId || null,
          cc: splitAddresses(v.cc),
          bcc: splitAddresses(v.bcc),
        });
        toast.success(`Invitation sent for ${formatDateTime(row.startsAt)}`);
        onDone();
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) {
          const error = normalizeError(e);
          setFormError(error.detail || error.title);
        }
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
      <DialogTitle id={titleId}>Schedule interview for {application.number}</DialogTitle>
      <FormProvider {...form}>
        <form onSubmit={(e) => void submit(e)} noValidate>
          <DialogContent className="flex flex-col gap-3">
            {formError ? <Alert severity="error">{formError}</Alert> : null}
            <p className="m-0 text-sm text-ink-2">
              {application.candidateName} · {application.jobTitle}
            </p>
            <SelectField<ScheduleFormValues>
              name="roundNo"
              label="Round"
              required
              placeholder={job.isLoading ? "Loading rounds…" : "Choose the round"}
              options={rounds.map((r) => ({ value: String(r.no), label: r.name }))}
            />
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <DateField<ScheduleFormValues> name="date" label="Date" required />
              <TimeField<ScheduleFormValues> name="time" label="Start time" required />
              <TextField<ScheduleFormValues>
                name="durationMinutes"
                label="Length (minutes)"
                required
                inputMode="numeric"
              />
            </div>
            <PlaceFields company={company} withNote />
            <MailFields
              company={company}
              applicationIds={ids}
              emailType="interview_invitation"
              what="an interview invitation"
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Cancel
            </Button>
            <SentHistoryIcon
              company={company}
              applicationId={application.id}
              emailType="interview_invitation"
              canView={canHistory}
            />
            <Button type="submit" variant="contained" disabled={schedule.isPending}>
              {schedule.isPending ? "Sending…" : "Schedule and send invitation"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}
