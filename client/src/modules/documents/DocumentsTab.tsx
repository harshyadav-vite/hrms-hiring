import { Alert, Button } from "@mui/material";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { normalizeError, toastApiError } from "@/api/errors";
import type { ApplicationDetail } from "@/api/hooks/applications";
import {
  downloadCompanyDocument,
  useCancelRequest,
  useDocumentEligibility,
  useDocumentRequest,
  useSendBackItem,
  useVerifyItem,
  type DocumentRequestView,
  type ItemState,
  type RequestItem,
  type RequestState,
} from "@/api/hooks/documents";
import { usePermission } from "@/shared/auth";
import { ToneChip, type Tone } from "@/shared/components/chips";
import { useConfirm } from "@/shared/components/confirm";
import { LoadingScreen } from "@/shared/components/feedback";
import { SentHistoryIcon } from "@/shared/components/sent-history";
import { DocumentViewer, companyDocumentSource } from "@/shared/components/viewer";
import { formatDate, formatDateTime } from "@/shared/utils/format";
import { useReasonLabels } from "@/shared/hooks/useReasonLabels";
import { REASON_MAX } from "./schemas";
import { SendBackDialog } from "./SendBackDialog";

const ITEM_CHIP: Record<ItemState, { label: string; tone: Tone }> = {
  waiting: { label: "Waiting", tone: "neutral" },
  uploaded: { label: "Uploaded", tone: "info" },
  verified: { label: "Verified", tone: "success" },
  needs_reupload: { label: "Needs re-upload", tone: "danger" },
};

const REQUEST_CHIP: Record<RequestState, { label: string; tone: Tone }> = {
  sent: { label: "Waiting for the candidate", tone: "info" },
  submitted: { label: "Submitted, to check", tone: "warning" },
  sent_back: { label: "Sent back", tone: "danger" },
  verified: { label: "Verified", tone: "success" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

const OPEN: RequestState[] = ["sent", "submitted", "sent_back"];

function answerText(answer: unknown): string {
  if (answer === null || answer === undefined || answer === "") return "";
  if (typeof answer === "boolean") return answer ? "Yes" : "No";
  if (typeof answer === "string" && /^\d{4}-\d{2}-\d{2}$/.test(answer)) return formatDate(answer);
  if (typeof answer === "string" || typeof answer === "number") return String(answer);
  return JSON.stringify(answer);
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

interface Props {
  company: string;
  application: ApplicationDetail;
}

/**
 * Tab 5, Documents: what was requested, what the candidate uploaded, and the review. The viewer sits
 * beside the list (right half on a wide screen). Verify / Needs re-upload are per item; Send back
 * emails one message for every item that needs a re-upload (one email, plan "Verifying documents").
 * Only the server decides who may act: buttons follow the permission keys, and every file opens through
 * the audited endpoints.
 */
export function DocumentsTab({ company, application }: Props) {
  const request = useDocumentRequest(company, application.id);
  if (request.isPending) return <LoadingScreen label="Loading documents…" />;
  if (request.isError) {
    return (
      <Alert
        severity="error"
        action={
          <Button color="inherit" size="small" onClick={() => void request.refetch()}>
            Try again
          </Button>
        }
      >
        {request.error.detail || "We could not load the documents."}
      </Alert>
    );
  }
  if (request.data === null) return <NoRequest company={company} application={application} />;
  return <RequestView company={company} application={application} request={request.data} />;
}

function NoRequest({ company, application }: Props) {
  const canRequest = usePermission("documents.request");
  const eligibility = useDocumentEligibility(company, application.id, canRequest);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="m-0 text-ink-2">No documents have been requested from this candidate yet.</p>
      {canRequest && eligibility.data ? (
        eligibility.data.eligible ? (
          <p className="m-0 text-ink-2">
            The candidate is ready: use <strong>Request documents</strong> above.
          </p>
        ) : (
          <p className="m-0 text-ink-3">{eligibility.data.reason}</p>
        )
      ) : null}
    </div>
  );
}

function RequestView({ company, application, request }: Props & { request: DocumentRequestView }) {
  const canVerify = usePermission("documents.verify");
  const canCancel = usePermission("documents.cancel");
  const canHistory = usePermission("messages.history.view");
  const confirm = useConfirm();
  const reasonLabels = useReasonLabels(company, "document_reupload");
  const verify = useVerifyItem(company);
  const sendBackItem = useSendBackItem(company);
  const cancel = useCancelRequest(company);
  const [selected, setSelected] = useState<string | null>(null);
  const [sendingBack, setSendingBack] = useState(false);

  const files = useMemo(
    () =>
      request.items.flatMap((item) =>
        item.files.map((file) => ({ ...file, itemLabel: item.label })),
      ),
    [request.items],
  );
  const current = files.find((f) => f.documentId === selected) ?? files[0] ?? null;
  const reviewing = request.state === "submitted" && canVerify;
  const flagged = request.items.filter((i) => i.state === "needs_reupload");
  const chip = REQUEST_CHIP[request.state];

  const onVerify = async (item: RequestItem) => {
    try {
      await verify.mutateAsync({ submissionId: item.submissionId });
      toast.success(`${item.label} verified`);
    } catch (e) {
      toastApiError(e, "We could not verify that item.");
    }
  };

  const onNeedsReupload = async (item: RequestItem) => {
    const answer = await confirm({
      title: `Ask for a new ${item.label}`,
      body: "The candidate sees this reason beside the item. Nothing is emailed until you press Send back.",
      confirmLabel: "Needs re-upload",
      reason: {
        label: "What should the candidate fix?",
        required: true,
        minLength: 1,
        options: reasonLabels,
      },
    });
    if (!answer) return;
    const reason = (answer.reason ?? "").trim();
    try {
      await sendBackItem.mutateAsync({ submissionId: item.submissionId, reason });
    } catch (e) {
      toastApiError(e, "We could not mark that item.");
    }
  };

  const onCancel = async () => {
    const answer = await confirm({
      title: "Cancel this document request",
      body: "The candidate goes back to the Interview stage and their documents section disappears. Uploaded files are kept for the record.",
      confirmLabel: "Cancel request",
      tone: "danger",
      reason: { label: "Reason", required: true, minLength: 1 },
    });
    if (!answer) return;
    try {
      await cancel.mutateAsync({
        requestId: request.id,
        reason: (answer.reason ?? "").trim().slice(0, REASON_MAX),
      });
      toast.success("Document request cancelled");
    } catch (e) {
      toastApiError(e, normalizeError(e).detail || "We could not cancel the request.");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {request.state === "verified" ? (
        <Alert severity="success">Documents verified. The set is locked for the candidate.</Alert>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <ToneChip tone={chip.tone} label={chip.label} />
        <span>Due {formatDate(request.dueDate)}</span>
        {request.overdue ? <ToneChip tone="danger" label="Overdue" /> : null}
        <span className="text-ink-3">
          Requested {formatDateTime(request.requestedAt)} by {request.requestedBy}
        </span>
        {request.submittedAt ? (
          <span className="text-ink-3">Submitted {formatDateTime(request.submittedAt)}</span>
        ) : null}
        <span className="ml-auto flex flex-wrap items-center gap-1">
          {reviewing ? (
            <span className="inline-flex items-center gap-0.5">
              <Button
                size="small"
                variant="contained"
                disabled={flagged.length === 0}
                onClick={() => setSendingBack(true)}
              >
                Send back
              </Button>
              <SentHistoryIcon
                company={company}
                applicationId={application.id}
                emailType="documents_reupload"
                canView={canHistory}
              />
            </span>
          ) : null}
          {canCancel && OPEN.includes(request.state) ? (
            <Button
              size="small"
              variant="outlined"
              color="error"
              disabled={cancel.isPending}
              onClick={() => void onCancel()}
            >
              Cancel request
            </Button>
          ) : null}
        </span>
      </div>
      {reviewing && flagged.length === 0 ? (
        <p className="m-0 text-xs text-ink-3">
          Verify each item, or mark it Needs re-upload with a reason. Send back is available once
          one item needs a re-upload.
        </p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <ul className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Requested documents">
          {request.items.map((item) => {
            const itemChip = ITEM_CHIP[item.state];
            const canReview = reviewing && item.state === "uploaded";
            return (
              <li key={item.itemId} className="rounded border border-line p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{item.label}</span>
                  <span className="text-xs text-ink-3">
                    {item.required ? "Required" : "Optional"}
                  </span>
                  <span className="ml-auto">
                    <ToneChip tone={itemChip.tone} label={itemChip.label} />
                  </span>
                </div>
                {item.reason ? (
                  <p className="mb-0 mt-1 text-sm text-ink-2">Reason given: {item.reason}</p>
                ) : null}
                {item.type === "file" ? (
                  item.files.length > 0 ? (
                    <ul className="m-0 mt-1 flex list-none flex-col gap-1 p-0">
                      {item.files.map((f) => (
                        <li key={f.documentId} className="flex items-center gap-2 text-sm">
                          <Button
                            size="small"
                            variant={current?.documentId === f.documentId ? "contained" : "text"}
                            onClick={() => setSelected(f.documentId)}
                            aria-label={`View ${f.filename}`}
                            aria-pressed={current?.documentId === f.documentId}
                          >
                            {f.filename}
                          </Button>
                          <span className="text-xs text-ink-3">{formatBytes(f.sizeBytes)}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mb-0 mt-1 text-sm text-ink-3">Nothing uploaded yet.</p>
                  )
                ) : (
                  <p className="mb-0 mt-1 text-sm">
                    {answerText(item.answer) || <span className="text-ink-3">No answer yet.</span>}
                  </p>
                )}
                {item.state === "verified" && item.verifiedBy ? (
                  <p className="mb-0 mt-1 text-xs text-ink-3">
                    Verified by {item.verifiedBy}
                    {item.verifiedAt ? ` on ${formatDateTime(item.verifiedAt)}` : ""}
                  </p>
                ) : null}
                {canReview ? (
                  <div className="mt-2 flex gap-1">
                    <Button
                      size="small"
                      variant="contained"
                      disabled={verify.isPending}
                      onClick={() => void onVerify(item)}
                      aria-label={`Verify ${item.label}`}
                    >
                      Verify
                    </Button>
                    <Button
                      size="small"
                      variant="outlined"
                      disabled={sendBackItem.isPending}
                      onClick={() => void onNeedsReupload(item)}
                      aria-label={`Needs re-upload for ${item.label}`}
                    >
                      Needs re-upload
                    </Button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
        <div className="h-[70vh] min-h-[420px]">
          {current ? (
            <DocumentViewer
              key={current.documentId}
              source={companyDocumentSource(company, current.documentId)}
              title={current.filename}
              download={() => downloadCompanyDocument(company, current.documentId)}
            />
          ) : (
            <p className="text-sm text-ink-3">Select an uploaded file to see it here.</p>
          )}
        </div>
      </div>

      {sendingBack ? (
        <SendBackDialog
          company={company}
          applicationId={application.id}
          requestId={request.id}
          items={flagged}
          onDone={() => setSendingBack(false)}
          onClose={() => setSendingBack(false)}
        />
      ) : null}
    </div>
  );
}
