import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useId, useState } from "react";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import { useMessage, useResendMessage } from "@/api/hooks/messages";
import { createChoiceChip } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";
import { formatDateTime } from "@/shared/utils/format";
import { SafeHtml } from "./SafeHtml";

export const StateChip = createChoiceChip("state", {
  queued: { label: "Queued", tone: "info" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  channel_off: { label: "Channel off", tone: "neutral" },
});

export interface MessageDialogProps {
  company: string;
  messageId: string;
  /** Resend needs `messages.resend`; the server checks it again. */
  canResend: boolean;
  onClose: () => void;
  /** Called with the id of the new message after a resend. */
  onResent?: (newId: string) => void;
}

/** One message from the send log: header facts, the (redacted, sanitised) text, attachments, Resend. */
export function MessageDialog({
  company,
  messageId,
  canResend,
  onClose,
  onResent,
}: MessageDialogProps) {
  const titleId = useId();
  const detail = useMessage(company, messageId);
  const resend = useResendMessage(company);
  const confirm = useConfirm();
  const [viewing, setViewing] = useState<{ id: string; name: string } | null>(null);
  const m = detail.data;

  const doResend = async () => {
    if (!m) return;
    const ok = await confirm({
      title: "Resend this email?",
      body: m.bodyHidden
        ? "A new email with a fresh link will be sent to the same person. The old link stops working."
        : "A new email with the same text will be sent to the same recipients.",
      confirmLabel: "Resend",
    });
    if (!ok) return;
    try {
      const made = await resend.mutateAsync(m.id);
      toast.success("The email was queued to be sent again");
      onResent?.(made.id);
    } catch (e) {
      toastApiError(e, "Could not resend the email");
    }
  };

  return (
    <>
      <Dialog open onClose={onClose} fullWidth maxWidth="md" aria-labelledby={titleId}>
        <DialogTitle id={titleId}>{m ? m.subject || "Message" : "Message"}</DialogTitle>
        <DialogContent dividers>
          {detail.isLoading ? <p role="status">Loading the message…</p> : null}
          {detail.isError ? <p role="alert">Could not load this message.</p> : null}
          {m ? (
            <div className="flex flex-col gap-3">
              <dl className="m-0 grid grid-cols-[8rem_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
                <dt className="text-ink-3">Type</dt>
                <dd className="m-0">{m.typeLabel}</dd>
                <dt className="text-ink-3">State</dt>
                <dd className="m-0 flex items-center gap-2">
                  <StateChip value={m.state} />
                  <span className="text-ink-3">
                    {m.attempts} attempt{m.attempts === 1 ? "" : "s"}
                  </span>
                </dd>
                <dt className="text-ink-3">Queued</dt>
                <dd className="m-0">{formatDateTime(m.queuedAt)}</dd>
                <dt className="text-ink-3">Sent</dt>
                <dd className="m-0">{m.sentAt ? formatDateTime(m.sentAt) : "—"}</dd>
                <dt className="text-ink-3">From</dt>
                <dd className="m-0">
                  {m.fromName ? `${m.fromName} <${m.fromEmail}>` : m.fromEmail || "—"}
                </dd>
                <dt className="text-ink-3">To</dt>
                <dd className="m-0">{m.to.join(", ") || "—"}</dd>
                {m.cc.length > 0 ? (
                  <>
                    <dt className="text-ink-3">Cc</dt>
                    <dd className="m-0">{m.cc.join(", ")}</dd>
                  </>
                ) : null}
                <dt className="text-ink-3">Triggered by</dt>
                <dd className="m-0">{m.triggeredBy}</dd>
                <dt className="text-ink-3">Channel</dt>
                <dd className="m-0">{m.channel === "whatsapp" ? "WhatsApp" : "Email"}</dd>
              </dl>

              {m.state === "failed" && (m.error || m.errorCode) ? (
                <Alert severity="error">
                  {m.error || "The message could not be sent."}
                  {m.errorCode ? (
                    <span className="mt-1 block text-xs">Technical code: {m.errorCode}</span>
                  ) : null}
                </Alert>
              ) : null}

              {m.bodyHidden ? (
                <Alert severity="info">
                  This message holds a one-time link or code, so its text is not shown here. It was
                  sent to the recipient as normal.
                </Alert>
              ) : (
                <SafeHtml html={m.bodyHtml} label="Message text" />
              )}

              {m.attachments.length > 0 ? (
                <section aria-label="Attachments">
                  <h3 className="m-0 mb-1 text-sm font-semibold">Attachments</h3>
                  <ul className="m-0 flex list-none flex-col gap-1 p-0">
                    {m.attachments.map((a, i) => (
                      <li
                        key={`${a.documentId ?? "x"}-${i}`}
                        className="flex items-center gap-2 text-sm"
                      >
                        <span>{a.filename}</span>
                        {a.documentId ? (
                          <Button
                            size="small"
                            onClick={() =>
                              setViewing({ id: a.documentId as string, name: a.filename })
                            }
                            aria-label={`View ${a.filename}`}
                          >
                            View
                          </Button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}

              {canResend && !m.canResend && m.resendBlockedReason ? (
                <p className="m-0 text-sm text-ink-3">{m.resendBlockedReason}</p>
              ) : null}
            </div>
          ) : null}
        </DialogContent>
        <DialogActions>
          {canResend && m?.canResend ? (
            <Button variant="contained" disabled={resend.isPending} onClick={() => void doResend()}>
              Resend
            </Button>
          ) : null}
          <Button onClick={onClose}>Close</Button>
        </DialogActions>
      </Dialog>
      {viewing ? (
        <Dialog
          open
          onClose={() => setViewing(null)}
          fullWidth
          maxWidth="lg"
          aria-label={viewing.name}
        >
          <DialogContent>
            <DocumentViewer
              source={companyDocumentSource(company, viewing.id)}
              title={viewing.name}
            />
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setViewing(null)}>Close</Button>
          </DialogActions>
        </Dialog>
      ) : null}
    </>
  );
}
