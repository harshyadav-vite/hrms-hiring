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
  FormHelperText,
} from "@mui/material";
import { useEffect, useId, useState } from "react";
import { Controller, FormProvider, useForm } from "react-hook-form";
import { applyFieldErrors, normalizeError } from "@/api/errors";
import {
  acceptOffer,
  declineOffer,
  downloadOfferLetter,
  publicOfferPdfPath,
  type OfferSection,
} from "@/api/hooks/offers";
import { COMPANY_INACTIVE_CODE, COMPANY_INACTIVE_MESSAGE } from "@/api/hooks/status";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { ReasonPicker, TextField, focusFirstInvalid } from "@/shared/components/fields";
import { DocumentViewer, publicSource } from "@/shared/components/viewer";
import { formatDateLong } from "@/shared/utils/format";
import {
  REASON_MAX,
  acceptSchema,
  declineSchema,
  type AcceptFormValues,
  type DeclineFormValues,
} from "./schemas";

const STATE: Record<OfferSection["state"], { label: string; tone: Tone }> = {
  released: { label: "Waiting for your answer", tone: "info" },
  accepted: { label: "Accepted", tone: "success" },
  declined: { label: "Declined", tone: "neutral" },
  withdrawn: { label: "Withdrawn", tone: "warning" },
  superseded: { label: "Replaced", tone: "neutral" },
};

function DeclineDialog({
  error,
  pending,
  options,
  onSubmit,
  onClose,
}: {
  options?: readonly string[] | undefined;
  error: string | null;
  pending: boolean;
  onSubmit(reason: string): void;
  onClose(): void;
}) {
  const titleId = useId();
  const form = useForm<DeclineFormValues>({
    resolver: zodResolver(declineSchema),
    defaultValues: { reason: "" },
  });
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs" aria-labelledby={titleId}>
      <DialogTitle id={titleId}>Decline this offer</DialogTitle>
      <FormProvider {...form}>
        <form
          noValidate
          onSubmit={(e) => void form.handleSubmit((v) => onSubmit(v.reason.trim()))(e)}
        >
          <DialogContent className="flex flex-col gap-3">
            <p className="m-0 text-sm">
              You are about to decline the offer. This cannot be undone from this page.
            </p>
            {error ? <Alert severity="error">{error}</Alert> : null}
            <Controller
              control={form.control}
              name="reason"
              render={({ field, fieldState }) => (
                <ReasonPicker
                  label="Reason (optional)"
                  options={options}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  maxLength={REASON_MAX}
                  error={fieldState.error?.message ?? null}
                />
              )}
            />
          </DialogContent>
          <DialogActions>
            <Button variant="text" onClick={onClose}>
              Keep the offer open
            </Button>
            <Button type="submit" variant="contained" color="error" disabled={pending}>
              {pending ? "Declining…" : "Decline offer"}
            </Button>
          </DialogActions>
        </form>
      </FormProvider>
    </Dialog>
  );
}

interface Props {
  token: string;
  data: unknown;
  refresh(): void;
  /** Labels of the company's "offer declined" reason list (empty: plain text box). */
  reasonOptions?: readonly string[] | undefined;
}

/**
 * The offer on the candidate's status page: the letter in the viewer with a download button, the
 * accept-by date, then a big **Accept** (tick "I accept" and type your full name, I06) and
 * **Decline** (reason optional). After the accept-by date the buttons stay (I05): only staff see an
 * Overdue flag. A withdrawn letter shows a short note and no letter. Nothing here says who released
 * the letter and there is no pay: the letter carries none (I04).
 */
export function OfferStatusSection({ token, data, refresh, reasonOptions }: Props) {
  const headingId = useId();
  const [view, setView] = useState<OfferSection>(data as OfferSection);
  useEffect(() => setView(data as OfferSection), [data]);
  const [declining, setDeclining] = useState(false);
  const [declineError, setDeclineError] = useState<string | null>(null);
  const [declinePending, setDeclinePending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const form = useForm<AcceptFormValues>({
    resolver: zodResolver(acceptSchema),
    defaultValues: { tick: false, fullName: "" },
  });
  const state = STATE[view.state];

  const adopt = (next: OfferSection) => {
    setView(next);
    refresh();
  };

  const onAccept = form.handleSubmit(
    async (values) => {
      setNotice(null);
      try {
        adopt(await acceptOffer(token, { accept: values.tick, fullName: values.fullName.trim() }));
      } catch (e) {
        const error = normalizeError(e);
        const placed = error.code === "VALIDATION_ERROR" && applyFieldErrors(e, form.setError);
        if (!placed) {
          setNotice(
            error.code === COMPANY_INACTIVE_CODE ? COMPANY_INACTIVE_MESSAGE : error.detail || error.title,
          );
          if (error.code === "OFFER_NOT_OPEN" || error.code === COMPANY_INACTIVE_CODE) refresh();
        }
      }
    },
    (errors) => focusFirstInvalid(errors, form.setFocus),
  );

  const onDecline = async (reason: string) => {
    setDeclinePending(true);
    setDeclineError(null);
    try {
      adopt(await declineOffer(token, reason));
      setDeclining(false);
    } catch (e) {
      const error = normalizeError(e);
      setDeclineError(
        error.code === COMPANY_INACTIVE_CODE ? COMPANY_INACTIVE_MESSAGE : error.detail || error.title,
      );
      if (error.code === "OFFER_NOT_OPEN" || error.code === COMPANY_INACTIVE_CODE) refresh();
    } finally {
      setDeclinePending(false);
    }
  };

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2
          id={headingId}
          className="m-0 text-2xl font-semibold"
          style={{ fontFamily: "var(--font-heading, 'Cormorant Garamond', serif)" }}
        >
          Your offer letter
        </h2>
        <ToneChip tone={state.tone} label={state.label} />
      </div>
      <p className="m-0 text-sm">
        Reference {view.referenceNo}. Position: <strong>{view.designation}</strong>. Proposed
        joining date: <strong>{formatDateLong(view.joiningDate)}</strong>.
        {view.canRespond ? (
          <>
            {" "}
            Please answer by <strong>{formatDateLong(view.acceptBy)}</strong>.
          </>
        ) : null}
      </p>

      {view.state === "withdrawn" ? (
        <Alert severity="warning">
          This offer has been withdrawn. The hiring team will get in touch with you.
        </Alert>
      ) : null}
      {view.state === "accepted" ? (
        <Alert severity="success">
          Thank you for accepting. We look forward to welcoming you on{" "}
          {formatDateLong(view.joiningDate)}.
        </Alert>
      ) : null}
      {view.state === "declined" ? (
        <Alert severity="info">You declined this offer. Thank you for letting us know.</Alert>
      ) : null}
      {notice ? (
        <Alert severity="error" onClose={() => setNotice(null)}>
          {notice}
        </Alert>
      ) : null}

      {view.documentPath ? (
        <div className="h-[70vh] min-h-[360px]" aria-label="Offer letter">
          <DocumentViewer
            source={publicSource(publicOfferPdfPath(token))}
            title={`Offer letter ${view.referenceNo}`}
            download={() => downloadOfferLetter(token)}
          />
        </div>
      ) : null}

      {view.canRespond ? (
        <FormProvider {...form}>
          <form
            noValidate
            onSubmit={(e) => void onAccept(e)}
            className="flex flex-col gap-3 rounded border border-line p-3"
            aria-label="Your answer"
          >
            <Controller
              control={form.control}
              name="tick"
              render={({ field, fieldState }) => (
                <div>
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={field.value}
                        onChange={(e) => field.onChange(e.target.checked)}
                        slotProps={{
                          input: { ref: field.ref, "aria-invalid": Boolean(fieldState.error) },
                        }}
                      />
                    }
                    label="I accept this offer"
                  />
                  {fieldState.error ? (
                    <FormHelperText error>{fieldState.error.message}</FormHelperText>
                  ) : null}
                </div>
              )}
            />
            <TextField<AcceptFormValues>
              name="fullName"
              label="Type your full name"
              required
              autoComplete="name"
              maxLength={200}
              hint="Type your name exactly as you applied. Your answer is recorded with the time."
            />
            <div className="flex flex-wrap gap-3">
              <Button
                type="submit"
                variant="contained"
                size="large"
                disabled={form.formState.isSubmitting}
                sx={{ minHeight: 48, minWidth: 160 }}
              >
                {form.formState.isSubmitting ? "Accepting…" : "Accept offer"}
              </Button>
              <Button
                variant="outlined"
                size="large"
                onClick={() => {
                  setDeclineError(null);
                  setDeclining(true);
                }}
                sx={{ minHeight: 48, minWidth: 160 }}
              >
                Decline
              </Button>
            </div>
          </form>
        </FormProvider>
      ) : null}

      {declining ? (
        <DeclineDialog
          error={declineError}
          options={reasonOptions}
          pending={declinePending}
          onSubmit={(reason) => void onDecline(reason)}
          onClose={() => setDeclining(false)}
        />
      ) : null}
    </section>
  );
}
