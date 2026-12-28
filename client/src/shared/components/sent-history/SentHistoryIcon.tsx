/* The popover is a role="dialog": Esc closes it, and hover only keeps it open while the pointer is over it. */
/* eslint-disable jsx-a11y/no-noninteractive-element-interactions */
import ClickAwayListener from "@mui/material/ClickAwayListener";
import IconButton from "@mui/material/IconButton";
import MuiLink from "@mui/material/Link";
import Popper from "@mui/material/Popper";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { useSentMessages, useSentSummary } from "@/api/hooks/sentHistory";
import { Icon } from "@/shared/components/feedback";
import { sentenceCase } from "@/shared/status";
import { formatDate, formatDateTime } from "@/shared/utils/format";
import "./sent-history.css";
import type { EmailType, SentMessage, SentSummary } from "./types";

export interface SentHistoryIconProps {
  company: string;
  /** One applicant: lists their emails. */
  applicationId?: string;
  /** Several applicants (bulk bar): "14 of 20 already have an interview invitation". */
  applicationIds?: string[];
  emailType?: EmailType;
  /** Caller passes usePermission("messages.history.view"); default true. */
  canView?: boolean;
}

const STATE_LABEL: Record<SentMessage["state"], string> = {
  queued: "Queued",
  sending: "Sending",
  sent: "Sent",
  failed: "Failed",
  channel_off: "Channel off",
};

function withArticle(phrase: string): string {
  const p = phrase.trim().toLowerCase();
  return `${/^[aeiou]/.test(p) ? "an" : "a"} ${p}`;
}

/**
 * The (i) beside every send button (plan "The (i) icon beside every send button"). Opens on hover,
 * keyboard focus and click/tap (click pins it open); Esc closes. Data loads only once it is opened.
 */
export function SentHistoryIcon({
  company,
  applicationId,
  applicationIds,
  emailType,
  canView = true,
}: SentHistoryIconProps) {
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const anchorRef = useRef<HTMLButtonElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const popId = useId();

  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);
  if (!canView) return null;

  const bulk = !applicationId && Boolean(applicationIds?.length);
  const show = () => {
    if (timer.current) clearTimeout(timer.current);
    setOpen(true);
  };
  const hideSoon = () => {
    if (pinned) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setOpen(false), 150);
  };
  const close = (returnFocus: boolean) => {
    setOpen(false);
    setPinned(false);
    if (returnFocus) anchorRef.current?.focus();
  };

  return (
    <>
      <IconButton
        ref={anchorRef}
        aria-label="Emails already sent"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        onMouseEnter={show}
        onMouseLeave={hideSoon}
        onFocus={show}
        onBlur={(e) => {
          if (
            !pinned &&
            !(
              e.relatedTarget instanceof Node &&
              document.getElementById(popId)?.contains(e.relatedTarget)
            )
          )
            hideSoon();
        }}
        onClick={() => {
          if (pinned) close(false);
          else {
            setPinned(true);
            show();
          }
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.stopPropagation();
            close(true);
          }
        }}
      >
        <Icon name="Info" size={16} decorative />
      </IconButton>
      <Popper
        open={open}
        anchorEl={anchorRef.current}
        placement="bottom-start"
        style={{ zIndex: 1300 }}
      >
        <ClickAwayListener
          onClickAway={(e) => !anchorRef.current?.contains(e.target as Node) && close(false)}
        >
          <div
            id={popId}
            role="dialog"
            aria-label="Email history"
            className="sh-pop"
            onMouseEnter={show}
            onMouseLeave={hideSoon}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.stopPropagation();
                close(true);
              }
            }}
          >
            {bulk ? (
              <BulkBody company={company} ids={applicationIds ?? []} emailType={emailType} />
            ) : (
              <SingleBody company={company} applicationId={applicationId} emailType={emailType} />
            )}
          </div>
        </ClickAwayListener>
      </Popper>
    </>
  );
}

function SingleBody({
  company,
  applicationId,
  emailType,
}: {
  company: string;
  applicationId: string | undefined;
  emailType: EmailType | undefined;
}) {
  const q = useSentMessages(company, applicationId, emailType, true);
  if (q.isLoading) return <p role="status">Loading email history…</p>;
  if (q.isError) return <p role="alert">Could not load the email history.</p>;
  const items = [...(q.data ?? [])].sort((a, b) => b.queuedAt.localeCompare(a.queuedAt));
  if (items.length === 0)
    return <p>No emails have been sent{emailType ? " of this type" : ""} yet.</p>;
  return (
    <ul className="sh-list" aria-label="Emails sent, newest first">
      {items.map((m) => (
        <li key={m.id}>
          <div className="sh-row1">
            <time dateTime={m.sentAt ?? m.queuedAt}>{formatDateTime(m.sentAt ?? m.queuedAt)}</time>
            <span className={`sh-chip sh-chip--${m.state}`}>{STATE_LABEL[m.state] ?? m.state}</span>
          </div>
          <div className="sh-type">{m.typeLabel}</div>
          <div className="sh-subject">{m.subject}</div>
          <div className="sh-meta">
            From {m.fromEmail} · Triggered by {m.triggeredBy}
          </div>
          <MuiLink
            component={Link}
            className="sh-link"
            to={`/c/${company}/settings/send-log?message=${encodeURIComponent(m.id)}`}
          >
            View message
          </MuiLink>
        </li>
      ))}
    </ul>
  );
}

export function summarySentence(s: SentSummary, emailType: EmailType | undefined): string {
  const label = emailType
    ? (s.byType.find((b) => b.emailType === emailType)?.label ?? sentenceCase(emailType))
    : "";
  if (emailType) return `${s.alreadySent.length} of ${s.total} already have ${withArticle(label)}`;
  const sent = s.byType.reduce((n, b) => n + b.count, 0);
  return `${sent} email${sent === 1 ? "" : "s"} already sent to ${s.total} selected`;
}

function BulkBody({
  company,
  ids,
  emailType,
}: {
  company: string;
  ids: string[];
  emailType: EmailType | undefined;
}) {
  const q = useSentSummary(company, ids, emailType, true);
  if (q.isLoading) return <p role="status">Checking email history…</p>;
  if (q.isError || !q.data) return <p role="alert">Could not load the email history.</p>;
  const s = q.data;
  return (
    <div>
      <p className="sh-summary" role="status">
        {summarySentence(s, emailType)}
      </p>
      {!emailType && s.byType.length > 0 && (
        <ul className="sh-list">
          {s.byType.map((b) => (
            <li key={b.emailType}>
              {b.label}: {b.count}
            </li>
          ))}
        </ul>
      )}
      {s.alreadySent.length > 0 && (
        <ul className="sh-list" aria-label="Applicants who already have this email">
          {s.alreadySent.map((a) => (
            <li key={a.applicationId}>
              <div className="sh-type">
                {a.number} · {a.candidateName}
              </div>
              <div className="sh-meta">Last sent {formatDate(a.lastSentAt)}</div>
            </li>
          ))}
        </ul>
      )}
      {s.sentWithin24h.length > 0 && (
        <p className="sh-warn">
          {s.sentWithin24h.length} of these {s.sentWithin24h.length === 1 ? "was" : "were"} sent the
          same email in the last 24 hours.
        </p>
      )}
    </div>
  );
}
