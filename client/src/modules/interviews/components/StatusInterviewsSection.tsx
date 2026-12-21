import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useRef, useState } from "react";
import { normalizeError, useIdempotentMutation } from "@/api/errors";
import {
  answerInterviewPublic,
  interviewIcsUrl,
  type StatusInterviewItem,
  type StatusInterviewsSection,
} from "@/api/hooks/interviews";
import { ReasonPicker } from "@/shared/components/fields";
import { formatDateLong, formatTime } from "@/shared/utils/format";
import { COMPANY_INACTIVE_CODE, COMPANY_INACTIVE_MESSAGE } from "@/api/hooks/status";
import { REASON_MAX } from "../schemas";

function isSection(data: unknown): data is StatusInterviewsSection {
  return (
    typeof data === "object" && data !== null && Array.isArray((data as { items?: unknown }).items)
  );
}

type Answer = { response: "confirmed" } | { response: "declined"; reason: string };

function DeclineDialog({
  pending,
  error,
  options,
  onSubmit,
  onClose,
}: {
  pending: boolean;
  options?: readonly string[] | undefined;
  error: string | null;
  onSubmit(reason: string): void;
  onClose(): void;
}) {
  const titleId = useId();
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const field = useRef<HTMLElement>(null);
  const empty = reason.trim() === "";
  return (
    <Dialog
      open
      onClose={onClose}
      fullWidth
      maxWidth="xs"
      aria-labelledby={titleId}
      slotProps={{ transition: { onEntered: () => field.current?.focus() } }}
    >
      <DialogTitle id={titleId}>Tell us why you cannot attend</DialogTitle>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (!empty) onSubmit(reason.trim());
        }}
      >
        <DialogContent className="flex flex-col gap-3">
          {error ? <Alert severity="error">{error}</Alert> : null}
          <ReasonPicker
            label="Reason"
            required
            options={options}
            value={reason}
            onChange={setReason}
            maxLength={REASON_MAX}
            inputRef={field}
            error={touched && empty ? "Please give a short reason" : null}
          />
        </DialogContent>
        <DialogActions>
          <Button variant="text" onClick={onClose}>
            Go back
          </Button>
          <Button type="submit" variant="contained" disabled={pending}>
            {pending ? "Sending…" : "Send"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

const STATE_NOTE: Record<StatusInterviewItem["state"], string | null> = {
  scheduled: null,
  postponed: "This interview has been postponed. We will email you the new date.",
  cancelled: "This interview has been cancelled.",
};

function Card({
  token,
  item,
  reasonOptions,
  onAnswered,
  onStale,
}: {
  token: string;
  reasonOptions?: readonly string[] | undefined;
  item: StatusInterviewItem;
  onAnswered(message: string): void;
  /** The server refused because the page is out of date (the company was deactivated). */
  onStale(): void;
}) {
  const headingId = useId();
  const [declining, setDeclining] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const answer = useIdempotentMutation<Answer, StatusInterviewsSection>({
    mutationFn: (a, ctx) => answerInterviewPublic(token, item.id, a, ctx.idempotencyKey),
  });
  const when =
    item.state === "scheduled" || item.state === "cancelled"
      ? `${formatDateLong(item.startsAt)}, ${formatTime(item.startsAt)} to ${formatTime(item.endsAt)}`
      : null;
  const submit = async (a: Answer) => {
    setError(null);
    try {
      await answer.mutateAsync(a);
      setDeclining(false);
      onAnswered(
        a.response === "confirmed"
          ? `Thank you. You have confirmed your ${item.roundName} interview.`
          : `Thank you for letting us know. We have recorded that you cannot attend the ${item.roundName} interview.`,
      );
    } catch (e) {
      const err = normalizeError(e);
      if (err.code === COMPANY_INACTIVE_CODE) onStale();
      setError(
        err.code === COMPANY_INACTIVE_CODE
          ? COMPANY_INACTIVE_MESSAGE
          : err.status === 409
            ? "This interview can no longer be answered here. Please reload the page."
            : "We could not save your answer. Please try again.",
      );
    }
  };
  const note = STATE_NOTE[item.state];
  return (
    <section
      aria-labelledby={headingId}
      id={`interview-${item.id}`}
      className="rounded-lg border border-line bg-surface p-4"
    >
      <h3
        id={headingId}
        className="m-0 text-xl font-semibold text-ink-1"
        style={{ fontFamily: "var(--font-heading)" }}
      >
        {item.roundName} interview
      </h3>
      {note ? (
        <p className="mb-0 mt-2 text-sm font-medium" role="note">
          {note}
        </p>
      ) : null}
      <dl className="m-0 mt-3 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-base">
        {when ? (
          <>
            <dt className="text-ink-3">When</dt>
            <dd className="m-0 font-medium">{when} (IST)</dd>
          </>
        ) : null}
        {item.mode === "in_person" && item.venue ? (
          <>
            <dt className="text-ink-3">Venue</dt>
            <dd className="m-0">{item.venue}</dd>
          </>
        ) : null}
        {item.mode === "virtual" && item.meetingUrl ? (
          <>
            <dt className="text-ink-3">Meeting link</dt>
            <dd className="m-0 break-all">
              {/^https:\/\//i.test(item.meetingUrl) ? (
                <a href={item.meetingUrl} target="_blank" rel="noopener noreferrer">
                  {item.meetingUrl}
                </a>
              ) : (
                item.meetingUrl
              )}
            </dd>
          </>
        ) : null}
      </dl>
      {item.state === "scheduled" && item.writtenTestFirst ? (
        <p className="mb-0 mt-3 text-base">A written test comes first.</p>
      ) : null}
      {item.candidateNote ? (
        <p className="mb-0 mt-3 whitespace-pre-line text-base">{item.candidateNote}</p>
      ) : null}

      {item.state === "scheduled" && item.response === "confirmed" ? (
        <p className="mb-0 mt-3 text-base font-medium">You have confirmed this interview.</p>
      ) : null}
      {item.state === "scheduled" && item.response === "declined" ? (
        <p className="mb-0 mt-3 text-base font-medium">
          You told us you cannot attend
          {item.responseReason ? `: ${item.responseReason}` : "."} Please contact the recruiter if
          this changes.
        </p>
      ) : null}

      {item.canRespond ? (
        <div className="mt-4 flex flex-col gap-2 sm:flex-row">
          {error && !declining ? (
            <Alert severity="error" className="sm:order-first sm:basis-full">
              {error}
            </Alert>
          ) : null}
          <Button
            variant="contained"
            size="large"
            disabled={answer.isPending}
            onClick={() => void submit({ response: "confirmed" })}
          >
            Confirm
          </Button>
          <Button
            variant="outlined"
            size="large"
            disabled={answer.isPending}
            onClick={() => {
              setError(null);
              setDeclining(true);
            }}
          >
            Can&apos;t attend
          </Button>
        </div>
      ) : null}
      {item.state === "scheduled" ? (
        <p className="mb-0 mt-3">
          <a
            href={interviewIcsUrl(token, item.icsUrl)}
            download="interview.ics"
            className="text-base"
          >
            Add to calendar
          </a>
        </p>
      ) : null}
      {declining ? (
        <DeclineDialog
          pending={answer.isPending}
          error={error}
          options={reasonOptions}
          onSubmit={(reason) => void submit({ response: "declined", reason })}
          onClose={() => setDeclining(false)}
        />
      ) : null}
    </section>
  );
}

/**
 * The `interviews` block of the candidate status page (CONTRACTS 6). Mobile-first cards with large
 * buttons; the answer is announced in a live region. Shows nothing the payload does not carry: no
 * panel, no staff, no test details beyond the fixed sentence.
 */
export function StatusInterviewsSectionView({
  token,
  data,
  refresh,
  reasonOptions,
}: {
  token: string;
  data: unknown;
  refresh(): void;
  reasonOptions?: readonly string[] | undefined;
}) {
  const [message, setMessage] = useState("");
  const headingId = useId();
  if (!isSection(data) || data.items.length === 0) return null;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h2
        id={headingId}
        className="m-0 text-2xl font-semibold text-ink-1"
        style={{ fontFamily: "var(--font-heading)" }}
      >
        {data.items.length === 1 ? "Your interview" : "Your interviews"}
      </h2>
      <div
        role="status"
        aria-live="polite"
        className={message ? "text-base font-medium" : "sr-only"}
      >
        {message}
      </div>
      {data.items.map((item) => (
        <Card
          key={item.id}
          token={token}
          item={item}
          reasonOptions={reasonOptions}
          onAnswered={(m) => {
            setMessage(m);
            refresh();
          }}
          onStale={refresh}
        />
      ))}
    </section>
  );
}
