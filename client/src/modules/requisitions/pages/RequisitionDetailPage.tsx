import { Alert, Button } from "@mui/material";
import { useState, type ReactNode } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useRequisition,
  useRequisitionAction,
  type Requisition,
  type RequisitionAction,
} from "@/api/hooks/requisitions";
import { useCurrentCompany, usePermission } from "@/shared/auth";
import { useConfirm } from "@/shared/components/confirm";
import { Icon, LoadingScreen, MessageScreen, NotFoundPage } from "@/shared/components/feedback";
import { HistoryTimeline, useHistory } from "@/shared/components/history";
import { PageHeader } from "@/shared/components/PageHeader";
import { formatDate, formatDateTime, formatINR } from "@/shared/utils/format";
import { REASON_LABEL, StateChip } from "../chips";
import { RequisitionFormDialog } from "../components/RequisitionFormDialog";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs font-semibold uppercase tracking-wide text-ink-3">{label}</dt>
      <dd className="m-0 text-ink-1">{children}</dd>
    </div>
  );
}

function budget(r: Requisition): string {
  if (r.budgetMin === null && r.budgetMax === null) return "—";
  if (r.budgetMin === null || r.budgetMax === null) return formatINR(r.budgetMax ?? r.budgetMin);
  return `${formatINR(r.budgetMin)} – ${formatINR(r.budgetMax)} per year`;
}

function RequisitionBody({ requisition, company }: { requisition: Requisition; company: string }) {
  const confirm = useConfirm();
  const canCreate = usePermission("requisitions.create");
  const canApprove = usePermission("requisitions.approve");
  const [editing, setEditing] = useState(false);
  const submit = useRequisitionAction(company, "submit");
  const approve = useRequisitionAction(company, "approve");
  const returnIt = useRequisitionAction(company, "return");
  const close = useRequisitionAction(company, "close");
  const history = useHistory(`/requisitions/${requisition.id}/history`);
  const r = requisition;
  const name = r.number ?? "this draft";
  const busy = submit.isPending || approve.isPending || returnIt.isPending || close.isPending;

  const run = async (
    action: RequisitionAction,
    mutate: (vars: { id: string; comment?: string }) => Promise<unknown>,
    options: Parameters<typeof confirm>[0],
    done: string,
  ) => {
    const answer = await confirm(options);
    if (!answer) return;
    try {
      await mutate({ id: r.id, ...(answer.reason ? { comment: answer.reason } : {}) });
      toast.success(done);
    } catch (e) {
      toastApiError(e, `Could not ${action} the requisition`);
    }
  };

  const onSubmit = () =>
    run(
      "submit",
      submit.mutateAsync,
      {
        title: "Submit for approval?",
        body: `Submit ${name} (${r.roleTitle}) to the HR admin. You cannot edit it while it waits for a decision.`,
        confirmLabel: "Submit",
      },
      "Submitted for approval",
    );
  const onApprove = () =>
    run(
      "approve",
      approve.mutateAsync,
      {
        title: `Approve ${name}?`,
        body: `${r.roleTitle}, ${r.openings} ${r.openings === 1 ? "opening" : "openings"}. An approved requisition is locked: it cannot be edited, and more openings need a new requisition.`,
        confirmLabel: "Approve",
        reason: { label: "Note (optional)", required: false },
      },
      `Approved ${name}`,
    );
  const onReturn = () =>
    run(
      "return",
      returnIt.mutateAsync,
      {
        title: `Return ${name}?`,
        body: `${r.raisedByName} can edit it and submit it again. Say what to change.`,
        confirmLabel: "Return",
        reason: { label: "Comment", required: true, minLength: 3 },
      },
      `Returned ${name}`,
    );
  const onClose = () =>
    run(
      "close",
      close.mutateAsync,
      {
        title: `Close ${name}?`,
        body: "A closed requisition no longer takes new job posts. This cannot be undone.",
        confirmLabel: "Close requisition",
        tone: "danger",
        reason: { label: "Note (optional)", required: false },
      },
      `Closed ${name}`,
    );

  // The server says what is possible now (state, separation of duties); the keys gate the buttons too.
  const a = {
    edit: r.actions.edit && canCreate,
    submit: r.actions.submit && canCreate,
    approve: r.actions.approve && canApprove,
    return: r.actions.return && canApprove,
    close: r.actions.close && canApprove,
  };
  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      {a.edit ? (
        <Button
          variant="outlined"
          startIcon={<Icon name="Pencil" size={15} decorative />}
          onClick={() => setEditing(true)}
        >
          Edit
        </Button>
      ) : null}
      {a.submit ? (
        <Button variant="contained" disabled={busy} onClick={() => void onSubmit()}>
          Submit for approval
        </Button>
      ) : null}
      {a.return ? (
        <Button variant="outlined" disabled={busy} onClick={() => void onReturn()}>
          Return…
        </Button>
      ) : null}
      {a.approve ? (
        <Button variant="contained" disabled={busy} onClick={() => void onApprove()}>
          Approve
        </Button>
      ) : null}
      {a.close ? (
        <Button variant="outlined" color="error" disabled={busy} onClick={() => void onClose()}>
          Close requisition
        </Button>
      ) : null}
    </div>
  );

  return (
    <>
      <PageHeader
        title={r.number ? `Requisition ${r.number}` : "Draft requisition"}
        subtitle={`${r.roleTitle} · ${r.departmentName}`}
        breadcrumbs={[
          { label: "Requisitions", to: `/c/${company}/requisitions` },
          { label: r.number ?? "Draft" },
        ]}
        actions={actions}
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <StateChip value={r.state} />
        {r.state === "approved" ? (
          <span className="inline-flex items-center gap-1 text-sm text-ink-2">
            <Icon name="Lock" size={14} decorative />
            Approved — locked
          </span>
        ) : null}
        {r.state === "closed" ? (
          <span className="inline-flex items-center gap-1 text-sm text-ink-2">
            <Icon name="Lock" size={14} decorative />
            Closed — locked
          </span>
        ) : null}
      </div>
      {r.state === "returned" && r.decisionNote ? (
        <Alert severity="warning" className="mb-3">
          Returned by {r.decidedByName ?? "the approver"}
          {r.decidedAt ? ` on ${formatDate(r.decidedAt)}` : ""}: {r.decisionNote}
        </Alert>
      ) : null}
      <section
        aria-labelledby="req-details"
        className="mb-6 rounded border border-line bg-surface p-4"
      >
        <h2 id="req-details" className="mb-3 mt-0 text-base font-semibold">
          Details
        </h2>
        <dl className="m-0 grid gap-x-6 gap-y-3 md:grid-cols-3">
          <Field label="Role">{r.roleTitle}</Field>
          <Field label="Department">
            {r.departmentName} ({r.departmentCode})
          </Field>
          <Field label="Reason">{REASON_LABEL[r.reason] ?? r.reason}</Field>
          {r.reason === "replacement" ? (
            <Field label="Replacing whom">{r.replacingWhom || "—"}</Field>
          ) : null}
          {r.reason === "rehire" ? (
            <>
              <Field label="Former employee">{r.formerEmployeeName || "—"}</Field>
              <Field label="Former employee ID">{r.formerEmployeeId || "—"}</Field>
            </>
          ) : null}
          <Field label="Grade or level">{r.grade || "—"}</Field>
          <Field label="Openings">{r.openings}</Field>
          <Field label="Budget">{budget(r)}</Field>
          <Field label="Target joining">{formatDate(r.targetJoining)}</Field>
          <Field label="Raised by">{r.raisedByName}</Field>
          <Field label="Created">{formatDateTime(r.createdAt)}</Field>
          {r.decidedByName ? (
            <Field label="Decided by">
              {r.decidedByName}
              {r.decidedAt ? ` · ${formatDateTime(r.decidedAt)}` : ""}
            </Field>
          ) : null}
          {r.decisionNote && r.state !== "returned" ? (
            <Field label="Decision note">{r.decisionNote}</Field>
          ) : null}
        </dl>
        <div className="mt-3">
          <Field label="Justification">
            <span className="whitespace-pre-wrap">{r.justification || "—"}</span>
          </Field>
        </div>
      </section>
      <section aria-labelledby="req-history">
        <h2 id="req-history" className="mb-2 mt-0 text-base font-semibold">
          History
        </h2>
        {history.isLoading ? <p>Loading history…</p> : null}
        {history.isError ? <Alert severity="error">We could not load the history.</Alert> : null}
        {history.data ? <HistoryTimeline items={history.data} /> : null}
      </section>
      {a.edit ? (
        <RequisitionFormDialog
          company={company}
          requisition={r}
          open={editing}
          onClose={() => setEditing(false)}
        />
      ) : null}
    </>
  );
}

/** Route `requisitions/:id`: the fields, the actions this user may take now, and the history. */
export default function RequisitionDetailPage() {
  const { id } = useParams();
  const company = useCurrentCompany()?.slug;
  const query = useRequisition(company ?? "", id);
  if (!company || !id) return <NotFoundPage />;
  if (query.isLoading) return <LoadingScreen label="Loading requisition…" />;
  if (query.isError) {
    if (query.error.status === 404) return <NotFoundPage />;
    return (
      <MessageScreen title="We could not load this requisition">
        {query.error.detail || query.error.title}
      </MessageScreen>
    );
  }
  if (!query.data) return <NotFoundPage />;
  return <RequisitionBody requisition={query.data} company={company} />;
}
