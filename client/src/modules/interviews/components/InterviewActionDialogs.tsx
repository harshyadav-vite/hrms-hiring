import { zodResolver } from "@hookform/resolvers/zod";
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormLabel,
  Radio,
  RadioGroup,
} from "@mui/material";
import { useId, useMemo, useState, type ReactNode } from "react";
import { Controller, FormProvider, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import {
  useCancelInterview,
  usePostponeInterview,
  useRescheduleInterview,
  useSetInterviewResponse,
  type InterviewRow,
} from "@/api/hooks/interviews";
import { usePermission } from "@/shared/auth";
import {
  DateField,
  ReasonPickerField,
  TextField,
  TimeField,
  focusFirstInvalid,
} from "@/shared/components/fields";
import { useReasonLabels } from "@/shared/hooks/useReasonLabels";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { formatDateTime } from "@/shared/utils/format";
import {
  REASON_MAX,
  reasonSchema,
  rescheduleSchema,
  responseSchema,
  splitAddresses,
  type ReasonFormValues,
  type RescheduleFormValues,
  type ResponseFormValues,
} from "../schemas";
import { isoToIst, istToIso } from "../time";
import { MailFields } from "@/shared/components/mail";
import { PlaceFields } from "./PlaceFields";

interface Props {
  company: string;
  interview: InterviewRow;
  onDone(): void;
  onClose(): void;
}

function Shell({
  title,
  titleId,
  onClose,
  onSubmit,
  children,
  actions,
}: {
  title: string;
  titleId: string;
  onClose(): void;
  onSubmit(): void;
  children: ReactNode;
  actions: ReactNode;
}) {
  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="sm"
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(onSubmit)}
    >
      <DialogTitle id={titleId}>{title}</DialogTitle>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        noValidate
      >
        <DialogContent className="flex flex-col gap-3">{children}</DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Close
          </Button>
          {actions}
        </DialogActions>
      </form>
    </Dialog>
  );
}

function Who({ interview }: { interview: InterviewRow }) {
  return (
    <p className="m-0 text-sm text-ink-2">
      {interview.candidateName} · {interview.roundName} · {formatDateTime(interview.startsAt)}
    </p>
  );
}

function staleOr(error: { code?: string; detail?: string; title: string }): string {
  return error.code === "STALE_WRITE"
    ? "Someone changed this interview while you had it open. Close this and try again."
    : error.detail || error.title;
}

/** Move to a new time or place. The answer goes back to Awaiting and the candidate is emailed. */
export function RescheduleDialog({ company, interview, onDone, onClose }: Props) {
  const titleId = useId();
  const canHistory = usePermission("messages.history.view");
  const reschedule = useRescheduleInterview(company);
  const [formError, setFormError] = useState<string | null>(null);
  const start = isoToIst(interview.startsAt);
  const postponed = interview.state === "postponed";
  const form = useForm<RescheduleFormValues>({
    resolver: zodResolver(rescheduleSchema),
    defaultValues: {
      date: postponed ? "" : start.date,
      time: postponed ? "" : start.time,
      durationMinutes: String(interview.durationMinutes),
      mode: interview.mode,
      venue: interview.venue,
      meetingUrl: interview.meetingUrl,
      senderId: interview.senderId ?? "",
      cc: "",
      bcc: "",
    },
  });
  const ids = useMemo(() => [interview.applicationId], [interview.applicationId]);
  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        await reschedule.mutateAsync({
          id: interview.id,
          startsAt: istToIso(v.date, v.time),
          durationMinutes: Number(v.durationMinutes),
          mode: v.mode,
          ...(v.mode === "in_person"
            ? { venue: v.venue.trim() }
            : { meetingUrl: v.meetingUrl.trim() }),
          senderId: v.senderId || null,
          cc: splitAddresses(v.cc),
          bcc: splitAddresses(v.bcc),
          expectedUpdatedAt: interview.updatedAt,
        });
        toast.success("Interview rescheduled and the candidate emailed");
        onDone();
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) setFormError(staleOr(normalizeError(e)));
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );
  return (
    <FormProvider {...form}>
      <Shell
        title={`Reschedule ${interview.number}`}
        titleId={titleId}
        onClose={onClose}
        onSubmit={() => void submit()}
        actions={
          <>
            <SentHistoryIcon
              company={company}
              applicationId={interview.applicationId}
              emailType="interview_changed"
              canView={canHistory}
            />
            <Button type="submit" variant="contained" disabled={reschedule.isPending}>
              {reschedule.isPending ? "Sending…" : "Reschedule and email"}
            </Button>
          </>
        }
      >
        {formError ? <Alert severity="error">{formError}</Alert> : null}
        <Who interview={interview} />
        {interview.response !== "awaiting" ? (
          <Alert severity="info">
            The candidate&apos;s answer goes back to Awaiting and they are asked to confirm again.
          </Alert>
        ) : null}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <DateField<RescheduleFormValues> name="date" label="Date" required />
          <TimeField<RescheduleFormValues> name="time" label="Start time" required />
          <TextField<RescheduleFormValues>
            name="durationMinutes"
            label="Length (minutes)"
            required
            inputMode="numeric"
          />
        </div>
        <PlaceFields company={company} />
        <MailFields
          company={company}
          applicationIds={ids}
          emailType="interview_changed"
          what="an interview update"
        />
      </Shell>
    </FormProvider>
  );
}

/** Postpone (no new time yet) or cancel: a reason, then the update email. */
export function ReasonDialog({
  company,
  interview,
  kind,
  onDone,
  onClose,
}: Props & { kind: "postpone" | "cancel" }) {
  const titleId = useId();
  const canHistory = usePermission("messages.history.view");
  const postpone = usePostponeInterview(company);
  const cancel = useCancelInterview(company);
  const action = kind === "postpone" ? postpone : cancel;
  const reasonOptions = useReasonLabels(
    company,
    kind === "postpone" ? "interview_postpone" : "interview_cancel",
  );
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ReasonFormValues>({
    resolver: zodResolver(reasonSchema),
    defaultValues: { reason: "", senderId: interview.senderId ?? "", cc: "", bcc: "" },
  });
  const ids = useMemo(() => [interview.applicationId], [interview.applicationId]);
  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        await action.mutateAsync({
          id: interview.id,
          reason: v.reason.trim(),
          senderId: v.senderId || null,
          cc: splitAddresses(v.cc),
          bcc: splitAddresses(v.bcc),
          expectedUpdatedAt: interview.updatedAt,
        });
        toast.success(kind === "postpone" ? "Interview postponed" : "Interview cancelled");
        onDone();
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) setFormError(staleOr(normalizeError(e)));
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );
  const word = kind === "postpone" ? "Postpone" : "Cancel interview";
  return (
    <FormProvider {...form}>
      <Shell
        title={`${kind === "postpone" ? "Postpone" : "Cancel"} interview for ${interview.number}`}
        titleId={titleId}
        onClose={onClose}
        onSubmit={() => void submit()}
        actions={
          <>
            <SentHistoryIcon
              company={company}
              applicationId={interview.applicationId}
              emailType="interview_changed"
              canView={canHistory}
            />
            <Button
              type="submit"
              variant="contained"
              color={kind === "cancel" ? "error" : "primary"}
              disabled={action.isPending}
            >
              {action.isPending ? "Sending…" : `${word} and email`}
            </Button>
          </>
        }
      >
        {formError ? <Alert severity="error">{formError}</Alert> : null}
        <Who interview={interview} />
        <p className="m-0 text-sm">
          {kind === "postpone"
            ? "The candidate is told the interview is postponed and a new date will follow. Use Reschedule later to set it."
            : "The candidate is told the interview is cancelled and the calendar entry is removed."}
        </p>
        <ReasonPickerField<ReasonFormValues>
          name="reason"
          label="Reason (internal)"
          required
          options={reasonOptions}
          rows={2}
          maxLength={REASON_MAX}
        />
        <MailFields
          company={company}
          applicationIds={ids}
          emailType="interview_changed"
          what="an interview update"
        />
      </Shell>
    </FormProvider>
  );
}

/** Record the answer a candidate gave by phone (response source: staff). */
export function ResponseDialog({ company, interview, onDone, onClose }: Props) {
  const titleId = useId();
  const setResponse = useSetInterviewResponse(company);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ResponseFormValues>({
    resolver: zodResolver(responseSchema),
    defaultValues: {
      response: interview.response === "declined" ? "declined" : "confirmed",
      reason: interview.responseReason,
    },
  });
  const response = useWatch({ control: form.control, name: "response" });
  const reasonOptions = useReasonLabels(company, "interview_cant_attend");
  const submit = form.handleSubmit(
    async (v) => {
      setFormError(null);
      try {
        await setResponse.mutateAsync({
          id: interview.id,
          response: v.response,
          ...(v.response === "declined" ? { reason: v.reason.trim() } : {}),
        });
        toast.success(v.response === "confirmed" ? "Marked as confirmed" : "Marked as declined");
        onDone();
      } catch (e) {
        if (!applyFieldErrors(e, form.setError)) setFormError(staleOr(normalizeError(e)));
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );
  return (
    <FormProvider {...form}>
      <Shell
        title={`Set response for ${interview.number}`}
        titleId={titleId}
        onClose={onClose}
        onSubmit={() => void submit()}
        actions={
          <Button type="submit" variant="contained" disabled={setResponse.isPending}>
            {setResponse.isPending ? "Saving…" : "Save response"}
          </Button>
        }
      >
        {formError ? <Alert severity="error">{formError}</Alert> : null}
        <Who interview={interview} />
        <p className="m-0 text-sm">
          Use this when the candidate answered by phone. No email is sent.
        </p>
        <Controller
          control={form.control}
          name="response"
          render={({ field }) => (
            <FormControl>
              <FormLabel id={`${titleId}-r`}>Their answer</FormLabel>
              <RadioGroup
                row
                aria-labelledby={`${titleId}-r`}
                value={field.value}
                onChange={(e) => field.onChange(e.target.value)}
              >
                <FormControlLabel value="confirmed" control={<Radio />} label="Confirmed" />
                <FormControlLabel value="declined" control={<Radio />} label="Can't attend" />
              </RadioGroup>
            </FormControl>
          )}
        />
        {response === "declined" ? (
          <ReasonPickerField<ResponseFormValues>
            name="reason"
            label="Internal note"
            required
            options={reasonOptions}
            rows={2}
            maxLength={REASON_MAX}
            hint="The reason they gave. Staff only: the candidate never sees this."
          />
        ) : null}
      </Shell>
    </FormProvider>
  );
}
